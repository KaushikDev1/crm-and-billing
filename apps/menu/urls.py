from django.urls import path

from . import views

urlpatterns = [
    path("", views.index, name="menu"),
    path("category/", views.edit, {"kind": "category"}, name="add_category"),
    path("category/<int:pk>/", views.edit, {"kind": "category"}, name="category"),
    path("item/", views.edit, {"kind": "item"}, name="add_item"),
    path("item/<int:pk>/", views.edit, {"kind": "item"}, name="item"),
    path("item/<int:pk>/photo/", views.photo, name="photo"),
    path("item/<int:item_id>/option/", views.edit, {"kind": "option"}, name="add_option"),
    path("item/<int:item_id>/option/<int:pk>/", views.edit, {"kind": "option"}, name="option"),
    path("import/", views.upload, name="import_menu"),
    path("prices/", views.upload, {"prices": True}, name="prices"),
    path("sample.csv", views.sample, name="sample_csv"),
    path("prices.csv", views.sample, {"prices": True}, name="prices_csv"),
]
