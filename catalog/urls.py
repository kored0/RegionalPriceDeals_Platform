"""URL routes for the catalog and operator dashboard."""
from django.urls import path

from . import views

app_name = "catalog"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("products/", views.product_list, name="product_list"),
    path("products/create/", views.product_create, name="product_create"),
    path("products/<int:pk>/", views.product_detail, name="product_detail"),
    path("products/<int:pk>/edit/", views.product_edit, name="product_edit"),
    path("stores/", views.store_list, name="store_list"),
    path("stores/create/", views.store_create, name="store_create"),
    path("stores/<int:pk>/edit/", views.store_edit, name="store_edit"),
    path("prices/new/", views.price_entry, name="price_entry"),
    path("baskets/", views.basket_list, name="basket_list"),
    path("baskets/create/", views.basket_create, name="basket_create"),
    path("baskets/<int:pk>/edit/", views.basket_edit, name="basket_edit"),
    path("baskets/<int:pk>/compare/", views.basket_compare, name="basket_compare"),
]
