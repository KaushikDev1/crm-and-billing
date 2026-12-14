from io import BytesIO

from django import forms
from PIL import Image


def normalized_png(upload):
    if not upload:
        return None
    if upload.size > 2 * 1024 * 1024:
        raise forms.ValidationError("Maximum upload size is 2 MB.")
    try:
        with Image.open(upload, formats=["PNG", "JPEG"]) as image:
            if image.width * image.height > 4_000_000:
                raise forms.ValidationError("Use an image below four megapixels.")
            image.thumbnail((512, 512))
            pixels = image.convert("RGBA")
            pixels.info.clear()
            output = BytesIO()
            pixels.save(output, format="PNG")
            return output.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise forms.ValidationError("Choose a valid PNG or JPEG.") from exc
