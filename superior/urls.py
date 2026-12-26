from django.urls import path
from tickets import views as v
from tickets.api import api
from django.views.i18n import set_language
from django.views.decorators.http import require_POST
urlpatterns = [
    path('api/v1/', api.urls),
    path('i18n/setlang/',require_POST(set_language),name='set_language'),
    path('',v.home,name='home'),path('concerts/<int:pk>/',v.concert_detail),path('shows/<int:pk>/',v.show_detail),path('shows/<int:pk>/checkout/',v.checkout),
    path('faq/',v.faq),path('register/',v.register),path('organizers/register/',v.organizer_register),path('login/<str:role>/',v.login),path('logout/',v.logout),path('challenge/leave/',v.leave_challenge),path('profile/',v.profile),path('password/',v.password_view),
    path('checkouts/<uuid:key>/', v.checkout_result, name='checkout_result'),
    path('orders/',v.orders),path('orders/<uuid:pk>/',v.order_detail),path('orders/<uuid:pk>/pay/',v.pay),path('orders/<uuid:pk>/edit/',v.edit_order),path('orders/<uuid:pk>/cancel/',v.cancel_order),
    path('manage/',v.dashboard),path('manage/profile/',v.organizer_profile),path('manage/orders/',v.organizer_orders),path('manage/reports/',v.reports),path('manage/orders/<uuid:pk>/release/',v.release_order),
    path('manage/<str:kind>/',v.management),path('manage/<str:kind>/<int:pk>/edit/',v.management),path('manage/<str:kind>/<int:pk>/remove/',v.remove_record),
]
