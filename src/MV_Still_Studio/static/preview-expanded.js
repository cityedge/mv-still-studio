"use strict";
class ExpandedPreview {
  constructor(player) {
    this.player=player;
    this.dialog=el('dialog','expanded-preview');this.dialog.id='expandedPreview';
    this.shell=el('div','expanded-shell');this.shell.tabIndex=-1;
    const head=el('div','expanded-head');this.title=el('strong');this.title.id='expandedPreviewTitle';
    this.current=el('span','preview-current');this.scale=el('select');this.scale.id='previewScale';
    this.scale.append(option('fit',''),option('native',''));this.scale.onchange=()=>{player.stage.classList.toggle('native-size',this.scale.value==='native');player.colorView.draw();};
    this.full=btn('',()=>this.fullscreen());this.full.id='previewFullscreen';
    this.exit=btn('',()=>this.close());this.exit.id='closeExpandedPreview';
    head.append(this.title,this.current,this.scale,this.full,this.exit);this.shell.append(head);
    this.dialog.append(this.shell);this.dialog.setAttribute('aria-labelledby','expandedPreviewTitle');document.body.append(this.dialog);
    this.dialog.addEventListener('close',()=>this.restore());
    this.dialog.addEventListener('cancel',event=>{
      if(document.fullscreenElement||performance.now()-(this.fullExit||0)<300) {
        event.preventDefault();if(document.fullscreenElement)document.exitFullscreen().catch(()=>{});
      }
    });
    document.addEventListener('fullscreenchange',()=>{
      if(this.wasFullscreen&&!document.fullscreenElement)this.fullExit=performance.now();
      this.wasFullscreen=!!document.fullscreenElement;this.labels();
    });
  }
  labels() {
    this.title.textContent=tr('拡大プレビュー','Expanded preview');
    this.scale.setAttribute('aria-label',tr('映像の表示サイズ','Video display size'));
    this.scale.options[0].textContent=tr('画面に合わせる','Fit to window');this.scale.options[1].textContent=tr('等倍（100%）','Actual size (100%)');
    this.full.textContent=document.fullscreenElement?tr('全画面を戻す','Exit fullscreen'):tr('全画面','Fullscreen');
    this.exit.textContent=tr('閉じる','Close');
  }
  open() {
    if(this.dialog.open)return;
    const p=this.player,running=p.running;p.pause();const position=p.position;
    p.expanded=true;this.shell.append(p.body,p.audio);this.dialog.showModal();
    p.labels();p.seek(position);if(running)p.play();this.exit.focus();
  }
  fullscreen() {
    // A dialog itself cannot enter fullscreen; its media/control wrapper can.
    const task=document.fullscreenElement?document.exitFullscreen():this.shell.requestFullscreen?.();
    if(task)task.catch(()=>{this.player.warning.hidden=false;this.player.warning.textContent=tr('全画面にできません。ウィンドウのサイズ変更をお使いください。','Fullscreen unavailable. Resize the preview window instead.');});
  }
  close(resume=true) {
    this.resumeOnClose=resume;
    if(document.fullscreenElement===this.shell)document.exitFullscreen().catch(()=>{});
    this.dialog.close();this.restore();
  }
  restore() {
    const p=this.player;if(!p.expanded)return;
    const running=p.running&&this.resumeOnClose!==false;p.pause();const position=p.position;
    p.expanded=false;p.stage.classList.remove('native-size');this.scale.value='fit';
    p.root.append(p.body,p.audio);p.labels();p.seek(position);
    if(running&&!p.collapsed)p.play();this.resumeOnClose=true;p.expand.focus();
  }
}
