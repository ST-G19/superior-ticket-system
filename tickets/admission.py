"""Optional per-process concurrency ceiling for checkout requests only."""
import re
from threading import BoundedSemaphore

from django.conf import settings
from django.http import HttpResponse, JsonResponse

CHECKOUT = re.compile(r'/(api/v1/)?shows/[0-9]+/checkout/?')


class CheckoutAdmission:
    def __init__(self, get_response):
        self.get_response = get_response
        limit = settings.CHECKOUT_IN_FLIGHT
        self.slots = BoundedSemaphore(limit) if limit else None

    def __call__(self, request):
        if self.slots is None or request.method != 'POST':
            return self.get_response(request)
        match = CHECKOUT.fullmatch(request.path_info)
        if not match or (not match[1] and request.POST.get('action') != 'create'):
            return self.get_response(request)
        if not self.slots.acquire(blocking=False):
            detail = 'Checkout is busy. Please retry shortly.'
            if match[1]:
                response = JsonResponse({'detail': detail}, status=429)
            else:
                message = '目前結帳人數較多，請稍後返回原頁重試。' if request.LANGUAGE_CODE == 'zh-hant' else detail
                response = HttpResponse(message, status=429, content_type='text/plain; charset=utf-8')
            response['Retry-After'] = '1'
            return response
        try:
            return self.get_response(request)
        finally:
            self.slots.release()
