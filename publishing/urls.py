"""URL routes for posts, preview, and post generators."""
from django.urls import path

from . import views

app_name = "publishing"

urlpatterns = [
    path("", views.post_list, name="post_list"),
    path("create/", views.post_create, name="post_create"),
    path("<int:pk>/edit/", views.post_edit, name="post_edit"),
    path("generate/", views.post_generators, name="post_generators"),
    path("generate/promo/", views.generate_promo_post, name="generate_promo"),
    path("generate/price/", views.generate_price_post, name="generate_price"),
    path("generate/basket/", views.generate_basket_post, name="generate_basket"),
    path("generate/new-store/", views.generate_new_store_post, name="generate_new_store"),
]
