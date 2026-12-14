"""Binary Star's node for the chat page's ComfyUI workflows (gateway/webui-models.py).

Open WebUI puts the pictures of an edit into a workflow's image nodes one each, in order, and leaves
the nodes it has no picture for as they are. The edit workflow has four of these, so an edit of one
picture and a combination of up to four use the same workflow: a node left empty gives no picture,
and Qwen-Image 2.1's text encoder skips it. Ideogram 4.6 wants each picture stretched to a multiple of
32 pixels first, which ComfyUI's resize node can't do to a missing one: StretchToMultiple does, and
passes no picture on as no picture (ReferenceMultiLatent skips it).
"""
import nodes
from comfy_extras.nodes_post_processing import scale_to_multiple_stretch


class OptionalImage:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"image": ("STRING", {"default": ""})}}

    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "load"
    CATEGORY = "image"

    def load(self, image):
        if not image.strip():
            return (None,)
        return (nodes.LoadImage().load_image(image)[0],)

    @classmethod
    def VALIDATE_INPUTS(cls, image):
        return True if not image.strip() else nodes.LoadImage.VALIDATE_INPUTS(image)


class StretchToMultiple:
    """ResizeImageMaskNode's "stretch to multiple" (lanczos), for a picture that may be missing."""
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"multiple": ("INT", {"default": 32, "min": 1, "max": 512})},
                "optional": {"image": ("IMAGE",)}}

    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "stretch"
    CATEGORY = "image"

    def stretch(self, multiple, image=None):
        if image is None:
            return (None,)
        return (scale_to_multiple_stretch(image, multiple, "lanczos"),)


NODE_CLASS_MAPPINGS = {"BinaryStarOptionalImage": OptionalImage, "BinaryStarStretchToMultiple": StretchToMultiple}
NODE_DISPLAY_NAME_MAPPINGS = {"BinaryStarOptionalImage": "Optional image (Binary Star)",
                              "BinaryStarStretchToMultiple": "Stretch to multiple, if any (Binary Star)"}
