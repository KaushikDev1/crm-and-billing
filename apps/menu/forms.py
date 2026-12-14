from django import forms

from apps.core.images import normalized_png
from .models import Category, ItemOption, MenuItem


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ["name", "position"]

    def clean_name(self):
        name = self.cleaned_data["name"]
        if Category.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This category already exists.")
        return name


class ItemForm(forms.ModelForm):
    image = forms.FileField(required=False, label="Photo (PNG or JPEG, up to 2 MB)")
    remove_image = forms.BooleanField(required=False)

    class Meta:
        model = MenuItem
        fields = ["name", "code", "category", "price", "gst_rate", "hsn",
                  "diet", "description", "available"]
        labels = {"hsn": "HSN (optional)", "gst_rate": "GST rate", "price": "Price (₹)"}
        widgets = {"description": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.all()

    def clean_code(self):
        code = self.cleaned_data["code"].upper()
        if MenuItem.objects.filter(code=code).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Code already used, including archived items.")
        return code

    def clean_image(self):
        return normalized_png(self.cleaned_data["image"])

    def save(self, commit=True):
        if self.cleaned_data["remove_image"]:
            self.instance.image_png = b""
        elif self.cleaned_data["image"]:
            self.instance.image_png = self.cleaned_data["image"]
        return super().save(commit=commit)


class OptionForm(forms.ModelForm):
    class Meta:
        model = ItemOption
        fields = ["kind", "name", "price"]

    def clean(self):
        data = super().clean()
        if ItemOption.objects.filter(item=self.instance.item, kind=data.get("kind"),
                                     name__iexact=data.get("name", "")).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This option already exists.")
        return data


class UploadForm(forms.Form):
    file = forms.FileField(label="UTF-8 CSV (up to 1 MB, 500 rows)")


class PriceForm(forms.Form):
    price = forms.DecimalField(max_digits=10, decimal_places=2, min_value=0)
