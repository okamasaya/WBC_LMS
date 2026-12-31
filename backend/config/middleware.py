from django.http import HttpResponse, JsonResponse


def locked_out(request, credentials=None, *args, **kwargs):
    detail = "ログインの失敗が続いたため、しばらく受け付けません。5分ほど待ってください"
    return JsonResponse({"detail": detail}, status=429)


class HealthCheckMiddleware:
    """Answer /healthz before host checks and HTTPS redirects.

    Load balancers call it by IP over HTTP. It does not touch the database, so a short
    database outage does not make the platform replace healthy containers.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == "/healthz":
            return HttpResponse("ok", content_type="text/plain")
        return self.get_response(request)
