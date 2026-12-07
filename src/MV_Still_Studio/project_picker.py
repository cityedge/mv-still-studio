"""A file dialog runs on its own main thread/process, outside HTTP worker threads."""
import sys
import json
import tkinter as tk
from tkinter import filedialog

root=tk.Tk();root.withdraw();root.attributes("-topmost",True)
try:
    ja=len(sys.argv)<3 or sys.argv[2]!="en"
    if sys.argv[1] in ("image", "video"):
        files = filedialog.askopenfilenames(parent=root, initialdir=sys.argv[3] if len(sys.argv)>3 else None,
            title=("取り込む素材を選択" if ja else "Select media to import"),
            filetypes=[("Still images", "*.png *.jpg *.jpeg *.webp") if sys.argv[1]=="image" else ("Video", "*.mp4 *.m4v *.webm")])
        path = json.dumps(list(files), ensure_ascii=False)
    elif sys.argv[1]=="comfy-batch":
        path=filedialog.askopenfilename(parent=root,
            title="普段使っている一番外側の起動バッチを選択" if ja else "Select your usual outermost ComfyUI launcher",
            filetypes=[("Windows batch files","*.bat *.cmd")])
    elif sys.argv[1]=="media-folder":
        path=filedialog.askdirectory(parent=root,initialdir=sys.argv[3] if len(sys.argv)>3 else None,
                                     title="素材フォルダーを選択" if ja else "Choose a media folder",mustexist=True)
    elif sys.argv[1]=="project":
        path=filedialog.askopenfilename(parent=root,title="プロジェクトを開く" if ja else "Open project",
                                       filetypes=[("MV Studio project","*.mvproj")])
    else:
        path=filedialog.askdirectory(parent=root,title="プロジェクトフォルダーを選択" if ja else "Choose project folder",mustexist=False)
    print(path or "")
finally:
    root.destroy()
