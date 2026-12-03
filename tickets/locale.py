"""Explicit UI preference wins; a first visit always starts in Traditional Chinese."""
from django.conf import settings
from django.middleware.locale import LocaleMiddleware
from django.utils import translation
from django.utils.cache import patch_vary_headers


class PreferredLocaleMiddleware(LocaleMiddleware):
    def process_request(self,request):
        choice=request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME)
        language=choice if choice in dict(settings.LANGUAGES) else settings.LANGUAGE_CODE
        translation.activate(language)
        request.LANGUAGE_CODE=translation.get_language()

    def process_response(self,request,response):
        response=super().process_response(request,response)
        patch_vary_headers(response,('Cookie',))
        return response
