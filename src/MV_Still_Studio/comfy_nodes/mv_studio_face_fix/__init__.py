from .nodes import StudioFaceComposite, StudioFacePrepare

NODE_CLASS_MAPPINGS = {
    "MVStudioFacePrepare": StudioFacePrepare,
    "MVStudioFaceComposite": StudioFaceComposite,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "MVStudioFacePrepare": "MV Studio · Prepare Tracked Faces",
    "MVStudioFaceComposite": "MV Studio · Composite Repaired Faces",
}

# Expose only the active node and its counters for this ticket. Older ComfyUI
# installations without the registry can still run the nodes.
try:
    from aiohttp import web
    from comfy_execution.progress import get_progress_state
    from server import PromptServer
except ImportError:
    pass
else:
    if getattr(PromptServer, "instance", None) is not None:
        @PromptServer.instance.routes.get("/mv-studio/live-progress/{ticket}")
        async def studio_progress(request):
            registry = get_progress_state()
            if registry.prompt_id == request.match_info["ticket"]:
                for key, item in reversed(registry.nodes.copy().items()):
                    if item["state"].value == "running":
                        return web.json_response({"node": key, "value": item["value"], "max": item["max"]})
            return web.json_response({})
