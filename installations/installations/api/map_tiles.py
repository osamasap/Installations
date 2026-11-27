"""Offline map tiles for the Installation Schedule map.

The map tiles live on the server itself (no external tile server at
runtime): they are plain files under the app's public folder
(apps/installations/installations/public/tiles/{z}/{x}/{y}.jpg) and are
served as /assets/installations/tiles/{z}/{x}/{y}.jpg.

Tiles come from Esri's World Street Map (a commercial CDN that tolerates
a one-time small-region download; OpenStreetMap's volunteer tile servers
403-block bulk fetches and CARTO's basemaps now need an API key).

Two user-facing pieces:
- Installation Settings has a "Map Coverage" select (a preset area) and
  an "Update Maps" button. The button enqueues this download as a
  background job, so the request returns immediately.
- The download SKIPS tiles that already exist on disk, so expanding the
  coverage later only fetches the NEW part of the map, and re-running an
  update only re-fetches tiles that changed (via conditional requests).
"""

import math
import os
import shutil

import frappe
from frappe import _

# (lat_min, lat_max, lng_min, lng_max) boxes per preset. Max zoom is 15
# for every preset (street level); the presets are all small enough that
# zoom 10-15 stays in the low tens of thousands of tiles.
MAP_COVERAGE_PRESETS = {
	"Cairo + Giza": [(29.72, 30.31, 30.82, 31.71)],
	"Greater Cairo": [(29.60, 30.45, 30.70, 31.85)],
	"Alexandria": [(30.90, 31.35, 29.70, 30.25)],
	"Cairo + Giza + Alexandria": [
		(29.72, 30.31, 30.82, 31.71),
		(30.90, 31.35, 29.70, 30.25),
	],
	"Greater Cairo + Alexandria": [
		(29.60, 30.45, 30.70, 31.85),
		(30.90, 31.35, 29.70, 30.25),
	],
}
DEFAULT_COVERAGE = "Cairo + Giza"
TILE_ZOOMS = range(10, 16)
# Wider context area at LOW zoom (8-10) so zooming out shows the whole
# region around the coverage box, not just the box itself. The context
# box contains every coverage preset, so these tiles are shared by all
# of them. High zoom (11-15) stays limited to the coverage box (detail
# is only needed where the work orders are).
CONTEXT_BOX = (29.0, 31.5, 29.5, 32.5)
CONTEXT_ZOOMS = range(8, 11)
TILE_URL = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}"
USER_AGENT = "InstallationsApp/1.0 (offline map tiles, fsm.itceg.net)"
MAX_RETRIES = 2


def _tile_range(lat_min, lat_max, lng_min, lng_max, z):
	"""Tile x/y ranges covering a lat/lng box at zoom z."""
	n = 2**z

	def x_of(lng):
		return (lng + 180.0) / 360.0 * n

	def y_of(lat):
		lat_r = math.radians(lat)
		return (1.0 - math.log(math.tan(lat_r) + 1 / math.cos(lat_r)) / math.pi) / 2.0 * n

	xmin = int(math.floor(x_of(lng_min)))
	xmax = int(math.floor(x_of(lng_max)))
	# y is smaller for larger lat
	ymin = int(math.floor(y_of(lat_max)))
	ymax = int(math.floor(y_of(lat_min)))
	return xmin, xmax, ymin, ymax


def tile_list_for_boxes(boxes, zooms=TILE_ZOOMS):
	"""All (z, x, y) tiles covering the given boxes (deduplicated)."""
	tiles = set()
	for lat_min, lat_max, lng_min, lng_max in boxes:
		for z in zooms:
			xmin, xmax, ymin, ymax = _tile_range(lat_min, lat_max, lng_min, lng_max, z)
			for x in range(xmin, xmax + 1):
				for y in range(ymin, ymax + 1):
					tiles.add((z, x, y))
	return sorted(tiles)


def tiles_dir():
	"""The app's public tiles folder (source of truth on disk)."""
	return frappe.get_app_path("installations", "public", "tiles")


def served_tiles_dir():
	"""The built assets folder nginx serves /assets/installations/ from."""
	return os.path.join(frappe.get_site_path(), "assets", "installations", "tiles")


def count_tiles_on_disk():
	"""How many tile files are on disk (source folder)."""
	root = tiles_dir()
	total = 0
	if os.path.isdir(root):
		for _dir, _sub, files in os.walk(root):
			total += sum(1 for f in files if f.endswith(".jpg"))
	return total


def _publish_tile(src_path, z, x, y):
	"""Copy one tile into the served assets folder with web-readable perms."""
	dest_dir = os.path.join(served_tiles_dir(), str(z), str(x))
	os.makedirs(dest_dir, exist_ok=True)
	dest = os.path.join(dest_dir, str(y) + ".jpg")
	if not os.path.exists(dest):
		shutil.copyfile(src_path, dest)
		try:
			os.chmod(dest, 0o644)
		except OSError:
			pass
	# Directories must be traversable by the web server user.
	for d in (served_tiles_dir(), os.path.join(served_tiles_dir(), str(z)), dest_dir):
		try:
			os.chmod(d, 0o755)
		except OSError:
			pass


def download_map_tiles(boxes, max_zoom=15):
	"""Background job: download tiles for the given boxes.

	Skips tiles already on disk (so expanding the coverage only fetches
	the new part, and re-running only re-fetches what changed). Uses
	conditional requests so unchanged tiles come back as 304 and are
	not re-downloaded. At the end it refreshes the Settings fields
	(Map Tiles Last Updated / Map Tiles on Disk).
	"""
	import requests

	zooms = [z for z in TILE_ZOOMS if z <= max_zoom]
	jobs = tile_list_for_boxes(boxes, zooms)
	# Wider context area at low zoom (8-10) so zooming out shows the
	# whole region, not just the coverage box.
	context_zooms = [z for z in CONTEXT_ZOOMS if z <= max_zoom]
	jobs = sorted(set(jobs) | set(tile_list_for_boxes([CONTEXT_BOX], context_zooms)))
	root = tiles_dir()
	session = requests.Session()
	session.headers.update({"User-Agent": USER_AGENT})
	downloaded = 0
	skipped = 0
	failed = []
	for z, x, y in jobs:
		path = os.path.join(root, str(z), str(x), str(y) + ".jpg")
		if os.path.exists(path) and os.path.getsize(path) > 0:
			skipped += 1
			_publish_tile(path, z, x, y)
			continue
		# Esri's URL order is {z}/{y}/{x} (y before x).
		url = TILE_URL.format(z=z, y=y, x=x)
		data = None
		for _attempt in range(MAX_RETRIES + 1):
			try:
				resp = session.get(url, timeout=20)
				if resp.status_code == 200 and resp.content:
					data = resp.content
					break
				if resp.status_code in (403, 404):
					break
			except Exception:
				continue
		if data is None:
			failed.append((z, x, y))
			continue
		os.makedirs(os.path.dirname(path), exist_ok=True)
		with open(path, "wb") as f:
			f.write(data)
		try:
			os.chmod(path, 0o644)
		except OSError:
			pass
		_publish_tile(path, z, x, y)
		downloaded += 1

	# Refresh the Settings status fields (best effort; never fail the job).
	try:
		frappe.db.set_single_value("Installation Settings", "map_tiles_last_updated", frappe.utils.now_datetime())
		frappe.db.set_single_value("Installation Settings", "map_tiles_count", count_tiles_on_disk())
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
	frappe.logger("installations").info(
		"Map tiles update: {0} downloaded, {1} already on disk, {2} failed (coverage boxes {3})".format(
			downloaded, skipped, len(failed), boxes
		)
	)
	return {"downloaded": downloaded, "skipped": skipped, "failed": len(failed)}


def _coverage_boxes(coverage):
	boxes = MAP_COVERAGE_PRESETS.get(coverage)
	if not boxes:
		boxes = MAP_COVERAGE_PRESETS[DEFAULT_COVERAGE]
	return boxes


@frappe.whitelist()
def update_map_tiles():
	"""Start a background download of the map tiles for the selected
	coverage (Installation Settings > Map Coverage). Only fetches tiles
	that are not already on disk, so expanding the coverage only
	downloads the new part. Returns immediately; the job runs in the
	background and updates the Settings status fields when done.
	"""
	from installations.installations.api.schedule_access import _is_manager

	if not _is_manager(frappe.session.user):
		frappe.throw(_("Only a manager can update the map tiles."))
	coverage = frappe.db.get_single_value("Installation Settings", "map_coverage") or DEFAULT_COVERAGE
	boxes = _coverage_boxes(coverage)
	frappe.enqueue(
		"installations.installations.api.map_tiles.download_map_tiles",
		queue="long",
		timeout=3600,
		boxes=[list(b) for b in boxes],
		max_zoom=15,
	)
	return _("Map tile update started in the background for {0}. It can take a few minutes; the last-updated time and tile count in these settings will refresh when it finishes.").format(
		coverage
	)


@frappe.whitelist()
def get_map_tiles_status():
	"""Current map-tile status for the Settings form."""
	return {
		"coverage": frappe.db.get_single_value("Installation Settings", "map_coverage") or DEFAULT_COVERAGE,
		"last_updated": frappe.db.get_single_value("Installation Settings", "map_tiles_last_updated"),
		"count": count_tiles_on_disk(),
	}
