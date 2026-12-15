from django.http import JsonResponse, HttpResponse
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.views.decorators.http import require_safe


@require_safe
def manifest(request, cafe):
    return JsonResponse({
        "name": "Cafe POS · " + cafe, "short_name": "Cafe POS", "display": "standalone",
        "start_url": "./", "scope": "./", "id": "./",
        "theme_color": "#103e35", "background_color": "#f4f6f3",
        "icons": [{"src": static(f"pos/icon-{n}.png"), "sizes": f"{n}x{n}", "type": "image/png"}
                  for n in (192, 512)],
    }, content_type="application/manifest+json")


@require_safe
def shell(request, cafe):
    # Deliberately omit request context, identity, held orders and CSRF secrets.
    return HttpResponse(render_to_string("billing/pos.html", {
        "shell": True, "catalog": [], "device": None, "slug": cafe,
    }))
