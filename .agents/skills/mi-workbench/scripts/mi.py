"""Client for the mi workbench. Run from the repository root with Python 3.10+."""
import argparse
import base64
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import sys
import uuid
import zipfile
from urllib.parse import urlencode, quote


def require(condition, message):
    if not condition:
        raise ValueError(message)


def request(path, data=None, binary=False):
    post = path == 'posts'
    key = 'MI_INGEST_TOKEN' if post else 'MI_REVIEW_TOKEN'
    token = os.getenv(key, '')
    require(re.fullmatch('[A-Za-z0-9_-]{43}', token), f'{key} 缺失或格式错误，请通过运行环境安全注入')
    conn = http.client.HTTPSConnection('mi.eviehe.cn', timeout=60)
    try:
        headers = {'Authorization': 'Bearer ' + token,
                   'Content-Type': 'application/zip' if post else 'application/json'}
        conn.request('GET' if data is None else 'POST', '/api/agent/' + path, data, headers)
        res = conn.getresponse()
        raw = res.read()
        if res.status not in (200, 201):
            msg = {401: '检查 ' + key, 409: '版本冲突，重新读取，禁止覆盖',
                   413: '缩小批次', 400: '检查参数、候选数量和图片格式'}
            raise ValueError(f'HTTP {res.status} ' + msg.get(res.status, '核对结果后再操作'))
        return raw if binary else json.loads(raw)
    finally:
        conn.close()


def preview(path):
    raw = path.read_bytes()
    if len(raw) <= 512 * 1024 and path.suffix.lower() in ('.jpg', '.jpeg', '.png', '.webp'):
        mime = {'.png': 'image/png', '.webp': 'image/webp'}.get(path.suffix.lower(), 'image/jpeg')
        return mime, raw
    from PIL import Image, ImageOps
    with Image.open(path) as src:
        im = ImageOps.exif_transpose(src).convert('RGBA')
        im.thumbnail((1200, 1200))
        bg = Image.new('RGB', im.size, 'white')
        bg.paste(im, mask=im.getchannel('A'))
        for quality in (86, 72, 55, 38):
            buf = io.BytesIO()
            bg.save(buf, 'JPEG', quality=quality)
            if buf.tell() <= 512 * 1024:
                return 'image/jpeg', buf.getvalue()
    raise ValueError('审核图超过 512 KiB')


def prepare(items, mode, folder):
    require(1 <= len(items) <= 20, '每批 1–20 稿')
    hashes = {}
    for item in items:
        if mode == 'create':
            key = item.pop('key', '').strip()
            require(key and not item.get('revision') and 'id' not in item, '新稿需唯一稳定 key')
            item.update(id=str(uuid.uuid5(uuid.NAMESPACE_URL, 'https://mi.eviehe.cn/reviews/' + key)), revision=0)
            for field in ('title', 'body'):
                if field + 'Options' in item:
                    item.setdefault(field, item[field + 'Options'][0])
            require(1 <= len(item['rows']) <= 60, '每稿 1–60 行')
        else:
            require(item['revision'] > 0 and item['id'], '补充内容需要原 id 和 revision')
        for i, row in enumerate(item.get('rows', [])):
            require('imageUpload' not in row, '使用 file 指定本地预览图')
            if 'file' in row:
                mime, raw = preview(folder / row.pop('file'))
                row['imageUpload'] = dict(mime=mime, base64=base64.b64encode(raw).decode())
                idx = row['index'] if mode == 'images' else i
                hashes[item['id'], idx] = '/api/images/' + hashlib.sha256(raw).hexdigest()
    require(len({x['id'] for x in items}) == len(items), '批次内稿件重复')
    return hashes


def deliver(args, doc, folder):
    mode = args.command
    if mode == 'post':
        buf = io.BytesIO()
        paths = [folder / p for p in doc['images']]
        require(1 <= len(paths) <= 30, '成品需要 1–30 张图')
        doc['images'] = []
        with zipfile.ZipFile(buf, 'w') as z:
            for i, path in enumerate(paths):
                ext = path.suffix.lower()
                require(ext in ('.jpg', '.jpeg', '.png', '.webp', '.gif') and
                        10 <= path.stat().st_size <= 8 * 1024**2, '成品格式或大小无效')
                name = f'{i:02}{ext}'
                doc['images'].append(name)
                z.write(path, name)
            z.writestr('post.json', json.dumps(doc, ensure_ascii=False))
        require(buf.tell() <= 128 * 1024**2, '成品超过 128 MiB')
        if not args.apply:
            return {'dryRun': True, 'images': len(paths), 'bytes': buf.tell()}
        result = request('posts', buf.getvalue())
        require(result.get('id') and result.get('count') == len(paths), '成品回执异常，请先核实')
        return result

    items = doc['items']
    hashes = prepare(items, mode, folder)
    payload = json.dumps(doc, ensure_ascii=False).encode()
    require(len(payload) <= 12 * 1024**2, '超过 12 MiB，请按稿件拆批')
    ids = [x['id'] for x in items]
    if not args.apply:
        return dict(dryRun=True, ids=ids, previews=len(hashes), bytes=len(payload))
    endpoint = {'create': 'reviews', 'options': 'reviews/options', 'images': 'reviews/images'}[mode]
    saved = request(endpoint, payload)['items']
    actual = {x['id']: x for x in request('reviews')['items']}
    require([x['id'] for x in saved] == ids, '回执 ID 不一致')
    for src, row in zip(items, saved):
        require(actual.get(row['id']) == row and row['revision'] == src['revision'] + 1,
                '回读版本或内容不一致，先检查工作台')
        for field in ('titleOptions', 'bodyOptions'):
            require(all(v in row.get(field, []) for v in src.get(field, [])), '候选未完整保存')
        if mode == 'create':
            require(len(src['rows']) == len(row['rows']) and
                    all(row[k] == src.get(k, '') for k in ('title', 'body', 'tags')), '稿件字段不一致')
    for (key, idx), ref in hashes.items():
        require(actual[key]['rows'][idx].get('image') == ref, '预览图哈希不一致')
    return [{'id': x['id'], 'revision': x['revision'], 'title': x['title'],
             'rows': len(x['rows']), 'status': x['status']} for x in saved]


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest='command', required=True)
    for mode in ('create', 'options', 'images', 'post'):
        cmd = sub.add_parser(mode)
        cmd.add_argument('manifest', type=Path)
        cmd.add_argument('--apply', action='store_true')
    sub.add_parser('reviews').add_argument('--id')
    cat = sub.add_parser('catalog')
    cat.add_argument('--category', default='')
    cat.add_argument('--offset', type=int, default=0)
    pic = sub.add_parser('image')
    pic.add_argument('reference')
    pic.add_argument('out', type=Path)
    args = parser.parse_args()
    if args.command == 'reviews':
        items = request('reviews')['items']
        if args.id:
            return next(x for x in items if x['id'] == args.id)
        return [{k: x.get(k) for k in ('id', 'revision', 'status', 'title')} for x in items]
    if args.command == 'catalog':
        return request('catalog?' + urlencode(dict(category=args.category, offset=args.offset, limit=100)))
    if args.command == 'image':
        ref = args.reference
        if re.fullmatch('/api/images/[a-f0-9]{64}', ref):
            path = 'reviews/image/' + ref.split('/')[-1]
        else:
            require(ref.startswith('/api/agent/catalog/image/'), '需要审核图引用或目录 imageRef')
            path = 'catalog/image/' + quote(ref.split('/')[-1], safe='%')
        data = request(path, binary=True)
        if path.startswith('reviews/'):
            require(hashlib.sha256(data).hexdigest() == path.split('/')[-1], '图片校验失败')
        with args.out.open('xb') as f:
            f.write(data)
        return {'bytes': len(data)}
    return deliver(args, json.loads(args.manifest.read_text(encoding='utf-8')), args.manifest.parent)


if __name__ == '__main__':
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (ValueError, OSError, KeyError, TypeError, ImportError, IndexError,
            AttributeError, StopIteration, http.client.HTTPException) as exc:
        sys.exit(f'{type(exc).__name__}: {exc}。写入异常先查回执和现有稿件，勿直接重发。')
