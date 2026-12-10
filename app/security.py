"""
HTTP security for every response, and friendly error pages.

Headers (checked by tests/test_security_headers.py):
  Content-Security-Policy  only our own scripts, styles and images may load;
                           no inline scripts, so injected <script> won't run
  Strict-Transport-Security (production) browsers use HTTPS only, for a year
  X-Frame-Options / frame-ancestors  nobody can put Northstar in a frame
                           (stops "clickjacking")
  X-Content-Type-Options   the browser must trust our file types
  Referrer-Policy          other sites don't see Northstar URLs
  Permissions-Policy       no camera, microphone or location
  Cache-Control: no-store  on pages for signed-in users, so client data
                           isn't left in shared or back-button caches

Sessions: 8 hours idle timeout (PERMANENT_SESSION_LIFETIME in config.py),
renewed on each request.
"""
from flask import render_template, request, session

CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data:",
    "connect-src 'self'",
    "font-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "frame-ancestors 'none'",
    "form-action 'self' https://login.microsoftonline.com",
])


def init_security(app):
    @app.before_request
    def _sliding_session():
        session.permanent = True

    @app.after_request
    def _headers(resp):
        h = resp.headers
        h.setdefault("Content-Security-Policy", CSP)
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("Referrer-Policy", "same-origin")
        h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if app.config.get("IS_PRODUCTION"):
            h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if not request.path.startswith("/static/") and resp.mimetype == "text/html":
            h.setdefault("Cache-Control", "no-store")
        return resp

    def _page(code, title, message):
        def handler(_err):
            return render_template("error.html", code=code, title=title, message=message), code
        return handler

    app.register_error_handler(400, _page(400, "Something in that request wasn't right",
                                          "Go back, check what you entered, and try again."))
    app.register_error_handler(403, _page(403, "You don't have access to this",
                                          "If you need it for your work, ask an admin to change your role."))
    app.register_error_handler(404, _page(404, "Not found",
                                          "This page doesn't exist, or you don't have access to it."))
    app.register_error_handler(500, _page(500, "Something went wrong on our side",
                                          "It has been logged. Try again in a minute; if it keeps happening, tell an admin."))
