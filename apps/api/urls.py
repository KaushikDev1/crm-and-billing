from django.urls import path

from . import views

urlpatterns = [
    path("menu/", views.Menu.as_view()),
    path("menu/<int:pk>/", views.MenuDetail.as_view()),
    path("bills/", views.Bills.as_view()),
    path("bills/review/", views.ReviewBill.as_view()),
    path("bills/<int:pk>/", views.BillDetail.as_view()),
    path("reports/", views.Sales.as_view()),
]
