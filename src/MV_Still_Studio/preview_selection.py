"""One source selection for the on-screen preview and review MP4 exports."""


import external_media


STAGES = ("upscale", "final", "draft", "rough")


def ordered(items, pick, latest):
    """Prefer the chosen job within a stage. Input order is newest first."""
    if pick:
        yield from (item for item in items if item["job"] == pick)
    if latest:
        yield from (item for item in items if item["job"] != pick)


def source(scene):
    stills=[] if scene.get("t2v") else list(reversed(scene.get("takes",[])))
    stills.sort(key=lambda item:item["job"]!=scene.get("chosen"))
    still=next((item for item in stills if item.get("image") and not item.get("missing_file") and (item["job"]==scene.get("chosen") or
                (item.get("still_role")!="end" and item["job"]!=scene.get("end_chosen")))),None)
    image="/img/"+still["image"] if still else ""
    # Candidate arrays are newest first. Finish stage outranks creation time;
    # within each stage an adopted completed candidate outranks newer alternatives.
    for mode in STAGES:
        pick="upscaled" if mode=="upscale" else mode
        prefix="/upscaled/" if mode=="upscale" else "/videos/"
        group=scene.get("upscales",[]) if mode=="upscale" else [v for v in scene.get("clips",[]) if v.get("mode")==mode]
        # A missing adopted take is not permission to substitute another performance.
        if mode!="upscale" and any(v["job"]==scene.get(pick) and v.get("missing_file") for v in group):
            continue
        completed=[item for item in group if item["status"]=="done" and not item.get("missing_file") and not item.get("short")
                   and not (item.get("stale") and (item.get("external") or item.get("imported_source")))]
        video=next(ordered(completed,scene.get(pick),True),None)
        if video:
            return {"kind":"video","url":prefix+video["job"]+".mp4","job":video["job"],
                    "mode":mode, **({"external":video["external"]} if video.get("external") else {}),
                    **({"timing_fit":video["timing_fit"]} if video.get("timing_fit") else {}),
                    **({"handles":video["handles"]} if video.get("handles") else {}),
                    "stale":bool(video.get("stale")),"fallback":image}
    return {"kind":"image" if image else "empty","url":image,"job":still["job"] if still else ""}


def export_media(selected,root,c=None):
    for url,kind in ((selected["url"],"video" if selected["kind"]=="video" else "still"),
                     (selected.get("fallback",""),"still")):
        for prefix,folder in (("/videos/","videos"),("/upscaled/","upscaled"),("/img/","images")):
            if url.startswith(prefix):
                filename=url[len(prefix):]
                path=root/folder/filename
                if folder=="videos" and selected.get("external"):
                    path=external_media.material_path(root,selected["external"]["path"],"video")
                elif folder=="images" and c is not None and not path.is_file():
                    row=c.execute("SELECT snapshot FROM takes WHERE image=? AND status='imported'",(filename,)).fetchone()
                    if row: path=external_media.candidate_path(root,folder,filename,row[0])
                if path.is_file():return str(path),kind
    return "","black"
