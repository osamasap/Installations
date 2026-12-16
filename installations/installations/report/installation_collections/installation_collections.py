from installations.installations.api.desk_reports import run

def execute(filters=None):
    return run('collections', filters or {})
