// Copyright (c) 2026, osamasap
// For license information, please see license.txt

// Installation Service Area form: type a place name for autocomplete, or
// paste a Google Maps link (or lat,lng) into "Location link" and press
// Enter - the pin is placed on the map and the area is saved with the
// name of the place.

frappe.ui.form.on("Installation Service Area", {
  onload(frm) {
    // Validate / repair existing location data.
    // The Geolocation field stores a GeoJSON FeatureCollection string.
    // A plain {lat, lng} string makes L.geoJson throw "Invalid GeoJSON
    // object" and breaks the map on the form, so convert it to GeoJSON
    // on load.
    if (frm.doc.location) {
      try {
        const loc =
          typeof frm.doc.location === "string"
            ? JSON.parse(frm.doc.location)
            : frm.doc.location;

        if (loc && typeof loc.lat === "number" && typeof loc.lng === "number") {
          // Plain {lat, lng} object - repair to GeoJSON
          if (loc.lat !== 0 || loc.lng !== 0) {
            frm.set_value("location", location_geojson_js(loc.lat, loc.lng));
          } else {
            // Clear invalid 0,0 coordinates
            frm.set_value("location", "");
          }
        } else if (loc && loc.lat === 0 && loc.lng === 0) {
          // Clear invalid 0,0 coordinates
          frm.set_value("location", "");
        }
      } catch (e) {
        // Invalid JSON, clear it
        frm.set_value("location", "");
      }
    }

    // Setup autocomplete when form loads
    setTimeout(() => {
      setup_location_autocomplete(frm);
      bind_location_link(frm);
    }, 100);
  },
  refresh(frm) {
    // Setup autocomplete on refresh as well
    setup_location_autocomplete(frm);
    bind_location_link(frm);
  },
});

function setup_location_autocomplete(frm) {
  // Get the service_area field
  const field = frm.fields_dict.service_area;
  if (!field) {
    return;
  }

  if (!field.$input || !field.$input.length) {
    return;
  }

  const inputEl = field.$input.get(0);
  if (!inputEl) {
    return;
  }

  // Avoid double-binding
  if (inputEl.__inst_autocomplete_bound) return;
  inputEl.__inst_autocomplete_bound = true;

  // Helper: debounce
  const debounce = (fn, wait = 300) => {
    let t;
    return (...args) => {
      clearTimeout(t);
      t = setTimeout(() => fn.apply(null, args), wait);
    };
  };

  // Create Awesomplete instance (bundled with Frappe Desk)
  const awesomplete = new Awesomplete(inputEl, {
    minChars: 2,
    autoFirst: true,
    filter: () => true, // we handle filtering via remote results
  });

  // Store awesomplete instance and data on input element for persistence
  inputEl.__inst_awesomplete = awesomplete;
  inputEl.__inst_currentResults = [];
  inputEl.__inst_lastQuery = null;

  const searchPlaces = debounce((q) => {
    // Get instances from input element (ensures persistence across callbacks)
    const awesompleteInstance = inputEl.__inst_awesomplete;

    if (!awesompleteInstance) {
      return;
    }

    if (!q || q.trim().length < 2) {
      awesompleteInstance.list = [];
      inputEl.__inst_lastQuery = null;
      return;
    }

    // Store the current query to identify stale responses
    const queryId = q.trim();
    inputEl.__inst_lastQuery = queryId;

    // Use backend API to avoid connection/CORS issues
    frappe.call({
      method:
        "installations.installations.api.geocoding.search_places",
      args: {
        query: q,
        limit: 7,
      },
      callback: (r) => {
        // Get instances from input element (ensures persistence)
        const awesompleteInstance = inputEl.__inst_awesomplete;
        const lastQuery = inputEl.__inst_lastQuery;

        if (!awesompleteInstance) {
          return;
        }

        // Only process if this is still the latest query (ignore stale responses)
        if (lastQuery === queryId) {
          if (r && r.message && Array.isArray(r.message)) {
            const results = r.message || [];
            inputEl.__inst_currentResults = results;
            // Safely map results and update autocomplete
            const autocompleteList = results
              .map((result) => result.label || result.value || "")
              .filter(Boolean); // Remove empty strings
            awesompleteInstance.list = autocompleteList;
          } else {
            inputEl.__inst_currentResults = [];
            awesompleteInstance.list = [];
          }
        }
      },
      error: () => {
        // Get instances from input element (ensures persistence)
        const awesompleteInstance = inputEl.__inst_awesomplete;
        const lastQuery = inputEl.__inst_lastQuery;

        // Only clear if this was the latest query
        if (lastQuery === queryId && awesompleteInstance) {
          inputEl.__inst_currentResults = [];
          awesompleteInstance.list = [];
        }
      },
    });
  }, 250);

  // Bind input listener
  field.$input.on("input", (e) => {
    const q = e.target.value;
    searchPlaces(q);
  });

  // When user chooses a suggestion
  inputEl.addEventListener("awesomplete-selectcomplete", (evt) => {
    const currentResults = inputEl.__inst_currentResults || [];
    const label = evt.text && (evt.text.value || evt.text);
    const match = currentResults.find((r) => r.label === label);
    if (!match) return;

    // Set name from selected location
    if (frm.doc.service_area !== match.value) {
      frm.set_value("service_area", match.value);
    }

    // Save location coordinates to the location field.
    // The Geolocation field stores a GeoJSON FeatureCollection string.
    // A plain {lat, lng} string makes L.geoJson throw "Invalid GeoJSON
    // object" and breaks the map on the form, so always write GeoJSON.
    const lat = parseFloat(match.lat);
    const lng = parseFloat(match.lng);

    // Only save if coordinates are valid (not 0,0 and within valid ranges)
    if (
      !isNaN(lat) &&
      !isNaN(lng) &&
      lat !== 0 &&
      lng !== 0 &&
      lat >= -90 &&
      lat <= 90 &&
      lng >= -180 &&
      lng <= 180
    ) {
      const locationData = location_geojson_js(lat, lng);

      if (frm.doc.location !== locationData) {
        frm.set_value("location", locationData);
      }
    }
  });
}

// ---------------------------------------------------------------------------
// Paste a location link: paste a Google Maps link or "lat, lng" into the
// Location link field and press Enter - the pin is placed on the map, the
// map moves to it, and the name is filled from the link when it is empty.
// ---------------------------------------------------------------------------

function parse_location_link_js(value) {
  if (!value || typeof value !== "string") return null;
  const text = value.trim();
  if (!text) return null;

  const valid = (lat, lng) => {
    lat = parseFloat(lat);
    lng = parseFloat(lng);
    if (isNaN(lat) || isNaN(lng)) return null;
    if (lat < -90 || lat > 90 || lng < -180 || lng > 180) return null;
    return { lat, lng };
  };

  // Plain "lat, lng"
  let m = text.match(/^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)$/);
  if (m) {
    const c = valid(m[1], m[2]);
    if (c) return c;
  }

  // Google Maps "@lat,lng" (e.g. /place/.../@30.0444,31.2357,17z)
  m = text.match(/@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)/);
  if (m) {
    const c = valid(m[1], m[2]);
    if (c) return c;
  }

  // Google Maps data param "!3dLAT!4dLNG"
  m = text.match(/!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)/);
  if (m) {
    const c = valid(m[1], m[2]);
    if (c) return c;
  }

  // Google Maps search URL: /maps/search/<lat>,<lng> (also /maps/search/<lat>,+<lng>)
  m = text.match(/\/search\/(-?\d+(?:\.\d+)?),\+?(-?\d+(?:\.\d+)?)/);
  if (m) {
    const c = valid(m[1], m[2]);
    if (c) return c;
  }

  // Query parameters: q / query / destination / center / ll
  try {
    const url = new URL(text);
    for (const key of ["q", "query", "destination", "center", "ll"]) {
      const raw = url.searchParams.get(key);
      if (raw) {
        const mm = raw
          .trim()
          .match(/^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)/);
        if (mm) {
          const c = valid(mm[1], mm[2]);
          if (c) return c;
        }
      }
    }
  } catch (e) {
    // Not a URL - nothing more to try
  }

  return null;
}

function extract_place_name_js(value) {
  // Google Maps /place/<name>/... - the place name is in the URL path
  const m = (value || "").match(/\/place\/([^\/\?]+)/);
  if (!m) return null;
  try {
    return decodeURIComponent(m[1].replace(/\+/g, " ")).trim() || null;
  } catch (e) {
    return null;
  }
}

function location_geojson_js(lat, lng) {
  // The GeoJSON FeatureCollection string Frappe stores for a Geolocation field
  return JSON.stringify({
    type: "FeatureCollection",
    features: [
      {
        type: "Feature",
        properties: {},
        geometry: { type: "Point", coordinates: [lng, lat] },
      },
    ],
  });
}

function set_location_from_coords(frm, lat, lng, raw_value) {
  if (isNaN(lat) || isNaN(lng)) return;
  const geojson = location_geojson_js(lat, lng);
  if (frm.doc.location !== geojson) {
    frm.set_value("location", geojson);
  }
  // Fill the name from a /place/<name>/ link when the name is empty,
  // so the area is saved with the name of the place or the customer.
  if (!frm.doc.service_area) {
    const name = extract_place_name_js(raw_value || "");
    if (name) frm.set_value("service_area", name);
  }
  // The Geolocation control recenters the map on the pin when its value is
  // set (fit_and_recenter_map); nudge it as well once the control has drawn.
  setTimeout(() => {
    const ctrl = frm.fields_dict.location;
    if (ctrl && ctrl.map && ctrl.map.setView) {
      ctrl.map.setView([lat, lng], 15);
    }
  }, 400);
}

function apply_location_link(frm, raw_value) {
  const value = (raw_value || "").trim();
  if (!value) return;

  // Fast path: parse in the browser, no round trip
  const parsed = parse_location_link_js(value);
  if (parsed) {
    set_location_from_coords(frm, parsed.lat, parsed.lng, value);
    return;
  }

  // Anything else that looks like a link (e.g. a maps.app.goo.gl short link)
  // is resolved on the server, which follows the redirect and parses it.
  if (/^https?:\/\//i.test(value)) {
    frappe.call({
      method:
        "installations.installations.api.geocoding.resolve_location_link",
      args: { value: value },
      callback: (r) => {
        if (r && r.message && r.message.lat != null && r.message.lng != null) {
          set_location_from_coords(
            frm,
            parseFloat(r.message.lat),
            parseFloat(r.message.lng),
            value
          );
        } else {
          frappe.msgprint(
            __("Could not understand the pasted location link. Location was left unchanged.")
          );
        }
      },
    });
    return;
  }

  frappe.msgprint(
    __("Could not understand the pasted location link. Location was left unchanged.")
  );
}

function bind_location_link(frm) {
  const field = frm.fields_dict.location_link;
  if (!field || !field.$input || !field.$input.length) return;
  const inputEl = field.$input.get(0);
  if (!inputEl) return;

  // Avoid double-binding
  if (inputEl.__inst_location_link_bound) return;
  inputEl.__inst_location_link_bound = true;

  // Apply once per distinct pasted value (Enter and change can both fire)
  const apply_once = () => {
    const value = (inputEl.value || "").trim();
    if (!value || value === inputEl.__inst_last_applied_link) return;
    inputEl.__inst_last_applied_link = value;
    apply_location_link(frm, value);
  };

  // Enter: apply immediately
  inputEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      apply_once();
    }
  });

  // Paste + blur / field change: apply as well
  field.$input.on("change", apply_once);
}
