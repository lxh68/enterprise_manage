"""Authenticated support tickets and private PNG attachments; JSON/file storage."""
import base64
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import hashlib
import os
import re
import struct
import uuid
import zlib
from utils import json_storage as storage

STATUSES = {'new':'待处理', 'processing':'处理中', 'resolved':'已解决'}


def text(value, limit, required=False):
    if not isinstance(value, str) or len(value) > limit or '\x00' in value:
        raise ValueError('文字格式或长度无效')
    value = value.strip()
    if required and not value:
        raise ValueError('标题、问题描述或处理结果不能为空')
    return value


def png(raw):
    if not 40 <= len(raw) <= 2*1024*1024 or raw[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError('仅接受客户端转换后的PNG图片，每张最多2MB')
    offset, count, image, ended = 8, 0, False, False
    while offset + 12 <= len(raw):
        size = struct.unpack_from('>I', raw, offset)[0]
        kind = raw[offset+4:offset+8]
        end = offset + 12 + size
        if end > len(raw) or zlib.crc32(raw[offset+4:end-4]) & 0xffffffff != struct.unpack_from('>I',raw,end-4)[0]:
            raise ValueError('图片数据损坏')
        if count == 0:
            if kind != b'IHDR' or size != 13:
                raise ValueError('PNG头无效')
            width, height = struct.unpack_from('>II',raw,offset+8)
            if not 0 < width <= 6000 or not 0 < height <= 6000 or width*height > 16000000:
                raise ValueError('图片尺寸过大')
        if kind == b'IDAT': image = True
        if kind == b'IEND':
            ended = size == 0 and end == len(raw)
            break
        if kind == b'acTL':
            raise ValueError('不支持动画图片')
        offset, count = end, count+1
    if not image or not ended:
        raise ValueError('PNG内容不完整')
    return raw


def handle(authority, user, operation, body):
    from controlled.authority import reject, ServiceError
    filename = authority.data/'bug_tickets.json'
    document = storage.load_json_data(filename, {'tickets':[]})
    if not isinstance(document, dict) or not getattr(document,'_json_writable',False) or not isinstance(document.get('tickets'),list):
        reject('storage','工单数据不可读，请联系管理员；未覆盖原文件')
    tickets = document['tickets']
    if any(not isinstance(t,dict) or not isinstance(t.get('id'),str) for t in tickets):
        reject('storage','工单结构异常')
    admin = user.get('role') == 'admin'
    owner = user['username'].casefold()
    def visible(ticket):
        return admin or ticket['owner'].casefold() == owner
    def public(ticket, full=False):
        result = deepcopy(ticket)
        result.pop('request_id',None); result.pop('fingerprint',None)
        if not full: result.pop('events',None)
        return result
    def save():
        if not storage.save_json_data(filename,document):
            reject('storage','工单保存未确认，请刷新后重试')
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    try:
        if operation == 'create':
            request = text(body.get('request_id'),64,True)
            if not re.fullmatch(r'[a-f0-9]{32}',request): raise ValueError('提交标识无效')
            title = text(body.get('title'),120,True)
            description = text(body.get('description'),6000,True)
            module = text(body.get('module',''),80)
            version = text(body.get('version',''),80)
            images = body.get('images',[])
            if not isinstance(images,list) or len(images)>5: raise ValueError('每单最多5张图片')
            payloads = []
            for image in images:
                if not isinstance(image,dict) or set(image) != {'name','content'}: raise ValueError('图片参数无效')
                name = text(image['name'],120,True)
                encoded = image['content']
                if not isinstance(encoded,str) or len(encoded)>2800000: raise ValueError('图片过大')
                payloads.append((name,png(base64.b64decode(encoded,validate=True))))
            fingerprint = hashlib.sha256((title+'\n'+description+'\n'+module+'\n'+version).encode()).hexdigest()
            fingerprint += ''.join(hashlib.sha256(raw).hexdigest() for _,raw in payloads)
            previous = next((t for t in tickets if t['owner'].casefold()==owner and t['request_id']==request),None)
            if previous:
                if previous['fingerprint'] != fingerprint: reject('conflict','上次提交内容已变化，请先核对是否已收到')
                return public(previous,True)
            if len(tickets)>=10000 or sum(t['owner'].casefold()==owner and t['status']!='resolved' for t in tickets)>=100:
                raise ValueError('工单数量达到限制，请联系管理员处理已有工单')
            identity = uuid.uuid4().hex
            folder = authority.files/'bug-images'/identity
            folder.mkdir(parents=True,mode=0o700)
            attachments=[]
            for index,(name,raw) in enumerate(payloads):
                attachment_id = uuid.uuid4().hex
                path = folder/(attachment_id+'.png')
                with path.open('xb') as stream:
                    stream.write(raw);stream.flush();os.fsync(stream.fileno())
                attachments.append({'id':attachment_id,'name':name,'size':len(raw)})
            ticket = {'id':identity,'number':'BUG-'+datetime.now(timezone(timedelta(hours=8))).strftime('%Y%m%d')+'-'+identity[:8].upper(),
                      'owner':user['username'],'owner_name':user.get('display_name') or user['username'],
                      'department':user.get('department_name',''),'title':title,'description':description,
                      'module':module,'version':version,'images':attachments,'status':'new','reply':'',
                      'created_at':now,'updated_at':now,'revision':1,'seen_revision':1,
                      'request_id':request,'fingerprint':fingerprint,'events':[]}
            tickets.append(ticket);save()
            return public(ticket,True)
        if operation in ('list','notifications'):
            selected = [t for t in tickets if visible(t)]
            if operation == 'notifications':
                selected = [t for t in selected if t['owner'].casefold()==owner and t['revision']>t['seen_revision']]
                return [public(t) for t in sorted(selected,key=lambda t:t['updated_at'],reverse=True)[:50]]
            status = body.get('status','')
            query = text(body.get('query',''),120).casefold()
            if status: selected = [t for t in selected if t['status']==status]
            if query: selected = [t for t in selected if query in (' '.join(str(t.get(k,'')) for k in ('number','title','owner','owner_name','description'))).casefold()]
            offset = body.get('offset',0)
            if type(offset) is not int or not 0<=offset<=10000: raise ValueError('分页无效')
            selected.sort(key=lambda t:t['updated_at'],reverse=True)
            return {'tickets':[public(t) for t in selected[offset:offset+50]],'total':len(selected)}
        identity = body.get('id')
        if not isinstance(identity,str) or not re.fullmatch('[a-f0-9]{32}',identity): raise ValueError('工单编号无效')
        ticket = next((t for t in tickets if t['id']==identity and visible(t)),None)
        if not ticket: reject('forbidden','无权访问此工单')
        if operation == 'get': return public(ticket,True)
        if operation == 'image':
            image = next((i for i in ticket['images'] if i['id']==body.get('image_id')),None)
            if not image: raise ValueError('图片不存在')
            path=authority.files/'bug-images'/identity/(image['id']+'.png')
            raw=path.read_bytes()
            if len(raw)!=image['size']: raise ValueError('图片内容异常')
            return {'name':image['name'],'content':base64.b64encode(raw).decode('ascii'),'mime':'image/png'}
        if operation == 'update':
            authority._admin(user)
            if type(body.get('revision')) is not int or body['revision']!=ticket['revision']: reject('conflict','工单已被修改，请刷新后重试')
            status=body.get('status');reply=text(body.get('reply',''),4000,status=='resolved')
            if status not in STATUSES: raise ValueError('工单状态无效')
            if ticket['status']==status and ticket['reply']==reply: return public(ticket,True)
            if len(ticket['events'])>=100: raise ValueError('此工单处理次数达到上限，请联系维护人员')
            ticket.update(status=status,reply=reply,updated_at=now,revision=ticket['revision']+1)
            ticket['events'].append({'at':now,'by':user['username'],'status':status,'reply':reply})
            save();return public(ticket,True)
        if operation == 'ack':
            if ticket['owner'].casefold()!=owner: reject('forbidden','只能确认自己的通知')
            revision=body.get('revision')
            if type(revision) is not int or not 1<=revision<=ticket['revision']: raise ValueError('通知版本无效')
            ticket['seen_revision']=max(ticket['seen_revision'],revision);save();return True
        raise ValueError('不支持的工单操作')
    except ServiceError: raise
    except (ValueError, TypeError, KeyError) as exc:
        reject('invalid',str(exc) if isinstance(exc,ValueError) else '工单参数无效')
    except OSError:
        reject('storage','工单或图片存储不可用，请联系管理员')
