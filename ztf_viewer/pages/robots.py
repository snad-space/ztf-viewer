from ztf_viewer.app import app
from ztf_viewer.web import file_response


@app.server.api_route("/robots.txt")
def robots():
    return file_response("static/txt/robots.txt", mimetype="text/plain")
