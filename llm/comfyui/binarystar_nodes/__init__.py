"""Binary Star's node for the chat page's ComfyUI workflows (gateway/webui-models.py).

Open WebUI puts the pictures of an edit into a workflow's image nodes one each, in order, and leaves
the nodes it has no picture for as they are. The edit workflow has four of these, so an edit of one
picture and a combination of up to four use the same workflow: a node left empty gives no picture,
and Qwen-Image 2.1's text encoder skips it.
"""
import nodes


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


NODE_CLASS_MAPPINGS = {"BinaryStarOptionalImage": OptionalImage}
NODE_DISPLAY_NAME_MAPPINGS = {"BinaryStarOptionalImage": "Optional image (Binary Star)"}
