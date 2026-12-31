"""Read-only dependency snapshots: current settings versus frozen pass-one graphs.

No uploads, queue submissions, model loads, schema migrations or project writes.
The collector runs under a project lease; network inspection runs after releasing it.
"""
import copy
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import comfy
import environment_check as env
import motion
import project_store
import prompt_enhancer
import upscale
import kandinsky_sr
import efrlfn_sr
import gpt_image
import video_models
import video_reference
import vocal_stems
import workflow_settings

IMAGE_LABELS = {comfy.QWEN21: "Qwen Image 2.1", comfy.ORIGINAL: "Qwen Image",
                comfy.HIDREAM: "HiDream-O1", comfy.ANIMA: "Anima"}


def signature(graph):
    """Only dependencies matter: ignore prompts, seeds and file bindings."""
    needs = env.graph_requirements({'graph': graph, 'group': 'video'}, None)
    return sorted((n['kind'], n['name'], n.get('loader', '')) for n in needs)


def video_label(config, reference):
    version = video_models.config_version(config)
    method = 'Best Face ID' if version == '2.3' else 'MSR'
    return 'LTX '+version+(' · '+method if reference.get('enabled') else '')


def video_graph(config, reference, t2v=False, flf2v=False):
    snap = {'config': config, 'video_reference': reference, 't2v': t2v, 'seed': 1, 'prompt': '', 'a': 0, 'b': 96}
    if flf2v: snap['end_still'] = 'inventory'
    ltx = video_models.require_ltx()
    return ltx.ltx_graph.build(snap, ltx.model_options(config['options']), '', Path('.'), ltx.pass1_dimensions(config), 0, 97)


def collect(studio, c, pid, root, runtime):
    rows = {}
    cuts = list(c.execute('SELECT * FROM cuts WHERE pid=? AND archived=0 ORDER BY ord', (pid,)))
    cfg, audio, _ = motion.project(c, pid)
    stem_state = vocal_stems.status(c, pid, audio, root)
    current = {}
    anima_library = None

    def add(group, label, graph, url, scene, **extra):
        # Group equal configurations, but keep every scene and saved candidate.
        issues = extra.pop('issues', [])
        origin = extra.pop('origin', None)
        key = json.dumps([group, label, url, signature(graph), issues, extra], sort_keys=True, ensure_ascii=False)
        if key not in rows:
            rows[key] = dict(id=hashlib.sha256(key.encode()).hexdigest()[:16], group=group,
                             label=label, graph=graph, url=url, scenes=[], origins=[], issues=issues, **extra)
        row = rows[key]
        if scene and scene not in row['scenes']: row['scenes'].append(scene)
        if origin: row['origins'].append(origin)

    default = studio.still_settings.model(c)
    for cut in cuts:
        scene = cut['id']
        fields = studio.still_settings.resolve(json.loads(cut['fields']),default)
        t2v = motion.text_input(cut)
        stills = [] if t2v else [fields]
        flf2v = motion.first_last(cut)
        if flf2v:
            end = prompt_enhancer.scene_value(cut, 'end_settings') or {}
            source = end.get('source', 'start')
            stills.append({**fields,'image_profile':studio.end_renderer(source, end.get('profile'), fields.get('image_profile')),
                           'image_method':'with_reference' if source=='start' else source})
        for fields in stills:
            graph, issues, notes, url = {}, [], [], ''
            label = fields.get('image_profile') or 'generic-image'
            method = fields.get('image_method', 'direct')
            try:
                profile = studio.renderer_for(fields)
                if profile == gpt_image.PROFILE:
                    add('image','GPT Image 2.6 · OpenAI API',{},'',scene,cloud=True,method=method,notes=notes)
                    continue
                config = studio.render_config(c, profile)
                url = comfy.normalize_url(config['url'])
                template = workflow_settings.image_template(config)
                label = IMAGE_LABELS[profile]
                # Same active branches as image production (two-stage edits need both).
                if profile == comfy.ANIMA:
                    if anima_library is None:
                        anima_library = comfy.anima.registry(studio.anima_registry_path())
                    opts = comfy.anima.effective(config, comfy.anima.scene_selection(cut), method, anima_library)
                    graph = comfy.anima.render_graph(template, '', 1, ['reference.png'] if method != 'direct' else [],
                                                     'inventory', options=opts)
                    if opts.get('adapter'):
                        label += ' · ' + ('SnapRef' if opts['adapter'] == 'snapref' else 'Ref-Adapter')
                    elif opts.get('lora'):
                        label += ' · ' + opts['lora']['name']
                    if opts.get('enhancer'):
                        graph.update(prompt_enhancer.graph(opts['enhancer'], ''))
                        label += ' · Prompt enhancer'
                else:
                    if method in studio.TWO or method == 'direct':
                        graph.update(comfy.graph(template, '', 1, [], True, 'inventory'))
                    if method != 'direct':
                        graph.update(comfy.graph(template, '', 1, ['reference.png'], method not in studio.TWO, 'inventory'))
                    for node in comfy.model_keys(template).values(): graph[node] = template[node]
                    if profile == comfy.QWEN21:
                        enabled = studio.qwen_enhancement(cut, config)
                        if enabled:
                            graph.update(prompt_enhancer.graph(enabled, ''))
                            label += ' · Prompt enhancer'
            except (ValueError, KeyError, TypeError) as error:
                issues.append(str(error))
            add('image', label, graph, url, scene, method=method, notes=notes, issues=issues)

        graph, issues, label, reference = {}, [], 'LTX', {}
        ltx23_pe = None
        url = comfy.normalize_url(cfg['url'])
        try:
            config = video_models.scene_config(cfg, cut)
            reference = video_reference.snapshot(c, pid, cut)
            label = video_label(config, reference) + (' · FLF2V' if flf2v else ' · T2V' if t2v else '')
            if vocal_stems.selected(cut):
                label += ' · Demucs'
                if not stem_state['stem']:
                    issues.append('現在の原曲に対応する分離WAVがありません / No isolated vocal track for this song')
            ltx = video_models.require_ltx()
            full = video_graph(config, reference, t2v, flf2v)
            graph = ltx.stage(full, 'draft', 'inventory', 'inventory')
            final = ltx.stage(full, 'final', 'inventory', 'inventory')
            current[scene] = {'signature': signature(final), 'reference': video_reference.for_stage(video_reference.effective(reference, config), 'draft'), 'label': label}
            graph.update(final)
            if config.get('enhancer'):
                if video_models.config_version(config) == '2.3':
                    # Choose the encoder only after inspecting this project's video endpoint.
                    ltx23_pe = dict(options={k:config['options'][k] for k in ('ltx_version','clip_name1','clip_name2')},
                                    frames=0 if t2v else 2 if flf2v else 1)
                else:
                    graph.update(prompt_enhancer.video_graph(config['enhancer'], config['options'], None,
                                                            images=[] if t2v else ['first','last'] if flf2v else ['first']))
                label += ' · Prompt enhancer'
        except (ValueError, KeyError, TypeError) as error:
            issues.append(str(error))
        add('video', label, graph, url, scene, issues=issues, ltx23_pe=ltx23_pe)

    by_scene = {cut['id']: cut for cut in cuts}
    for clip in c.execute("SELECT * FROM clips WHERE pid=? AND mode='draft' AND status='done' ORDER BY n DESC", (pid,)):
        scene = clip['cut']
        if scene not in by_scene: continue
        graph, issues, snap, label = {}, [], {}, 'LTX'
        source = root/'jobs'/clip['job']/'full.json'
        try:
            snap = json.loads(clip['snap'])
            label = video_label(snap['config'], snap.get('video_reference', {})) + (' · FLF2V' if snap.get('end_still') else ' · T2V' if snap.get('t2v') else '')
            if snap.get('vocal_stem'):
                label += ' · Demucs'
            if not clip['cache'] or not project_store.asset_path(root, clip['cache']).is_file():
                issues.append('保存済みlatentがありません。1パスの作り直しが必要です / Saved latent missing; regenerate pass 1')
            if not source.is_file():
                raise ValueError('保存済みワークフローがありません。再開構成は特定できません / Saved workflow missing; resume dependencies unknown')
            ltx = video_models.require_ltx()
            full = json.loads(source.read_text('utf-8'))
            if full.get('530', {}).get('class_type') != 'ImageFromBatch':
                full = ltx.ltx_graph.convert_saved_draft(full, '', Path('.'), snap, 0)
            graph = ltx.stage(full, 'final', 'inventory', 'inventory')
        except (OSError, ValueError, KeyError, TypeError) as error:
            issues.append(str(error))
        now = current.get(scene, {})
        original_ref = video_reference.for_stage(video_reference.effective(snap.get('video_reference', {}), snap.get('config', {})), 'draft')
        changed = bool(now and (now['signature'] != signature(graph) or
                       now['reference'] != original_ref or
                       vocal_stems.guide_changed(snap, vocal_stems.selected(by_scene[scene]), stem_state)))
        origin = {'scene': scene, 'job': clip['job'], 'number': clip['n'],
                  'selected': by_scene[scene]['draft_pick'] == clip['job'], 'changed': changed,
                  'current': now.get('label', ''), 'reference': original_ref.get('name', '') if original_ref.get('enabled') else ''}
        # Never substitute current options or auto-resolve frozen graph filenames.
        add('resume', label, graph, comfy.normalize_url(cfg['url']), scene, issues=issues, origin=origin)

    post = c.execute('SELECT model FROM post_config WHERE pid=?', (pid,)).fetchone()
    model = post[0] if post else upscale.MODEL
    local = {item['id']: item for item in env.local_features(runtime)}
    post_rows = []
    for key, purpose in ((model, 'upscale'), ('media', 'export')):
        if key in upscale.REMOTE:
            label = efrlfn_sr.LABEL if key==efrlfn_sr.MODEL else "Kandinsky Video SR · INT8 / Triton"
            post_rows.append(dict(id=key,label=label,group="post",purpose=purpose,
                                  scenes=[cut["id"] for cut in cuts],url=project_store.endpoint_settings(runtime)["default"]))
            continue
        item = copy.deepcopy(local.get(key, {'id': key, 'label': key, 'requirements': [], 'status': 'unknown'}))
        item.update(group='post', purpose=purpose, scenes=[cut['id'] for cut in cuts])
        post_rows.append(item)
    return {'project_id': pid, 'scene_count': len(cuts), 'default_model': cfg['default_model'],
            'snapshot_at': datetime.now(timezone.utc).isoformat(), 'rows': list(rows.values())+post_rows,
            'media_requirements': local['media']['requirements']}


def report(snapshot, check_environment=False):
    """Inspect only each configuration's actual endpoint; never try a different one."""
    result = copy.deepcopy(snapshot)
    urls = list(dict.fromkeys(row['url'] for row in result['rows'] if row.get('url')))
    servers = []
    if check_environment:
        with ThreadPoolExecutor(max_workers=6) as pool:
            servers = list(pool.map(env.inspect_server, urls))
    by_url = {s['url']: s for s in servers}
    for row in result['rows']:
        if row.get('cloud'):
            row.pop("graph")
            ok = gpt_image.registered()
            row.update(requirements=[{"kind":"credential", "name":"OpenAI API key · Windows",
                        "status":"present" if ok else "missing"}], local_requirements=[],
                       status="available" if ok else "needs_setup")
            row["notes"].append("キー登録のみ確認。API通信なし / Local registration only. No API call.")
            continue
        if row['group'] == 'post':
            if row['id'] in upscale.REMOTE:
                server=by_url.get(row['url'],{})
                info=server.get("info")
                engine, node = ((efrlfn_sr, efrlfn_sr.NODE) if row["id"]==efrlfn_sr.MODEL
                                else (kandinsky_sr, kandinsky_sr.LOADER))
                runtime=engine.runtime_info(row["url"]) if node in (info or {}) else None
                row["requirements"]=engine.requirements(info,runtime)+result["media_requirements"]
                statuses={r["status"] for r in row["requirements"]}
                row["status"]="needs_setup" if "missing" in statuses else "unknown" if "unknown" in statuses else "available"
            continue
        server = by_url.get(row['url'], {})
        info = server.get('info') if server.get('connected') else None
        needs = env.graph_requirements({'graph': row.pop('graph'), 'group': row['group'],
                                        'ltx23_pe': row.pop('ltx23_pe', None)}, info)
        for item in needs:
            if item['status'] == 'unknown':
                item['reason'] = ['未確認（未接続、またはローダー未導入）', 'Unknown (offline, not checked, or loader missing)']
        row['requirements'] = needs
        row['local_requirements'] = result['media_requirements'] if row['group'] in ('video', 'resume') else []
        combined = needs + row['local_requirements']
        row['status'] = ('review' if row['issues'] else 'needs_setup' if any(n['status'] == 'missing' for n in combined)
                         else 'unknown' if not needs or any(n['status'] == 'unknown' for n in combined) else 'available')
    result.pop('media_requirements')
    result['checked_at'] = datetime.now(timezone.utc).isoformat() if check_environment else None
    result['servers'] = [{k: v for k, v in s.items() if k != 'info'} for s in servers]
    return result
