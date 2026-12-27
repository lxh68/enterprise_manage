# -*- coding: utf-8 -*-
"""Server-side overnight acquisition scheduler.

Runs inside the isolated service process: every night at 22:00 Shanghai time it
walks the enabled 国际商务部 salesperson accounts, generates a random persona, runs
a small discovery batch and then analyses the new customers one by one. It never
touches permissions, department assignment or any other account's data.
"""
import hashlib
import logging
import threading
import time

from modules.marketing import auto_acquisition as policy

LOG = logging.getLogger(__name__)


class AutoAcquisitionScheduler:
    def __init__(self, authority, *, backend=None, clock=None, rng=None, interval=60):
        self.authority = authority
        self.clock = clock
        self.rng = rng
        self.interval = interval
        self._backend = backend
        self._thread = None
        self._stop = threading.Event()
        self._active = set()
        self._lock = threading.RLock()

    # -- wiring ---------------------------------------------------------
    def backend(self):
        if self._backend is None:
            with self.authority.lock:
                if not hasattr(self.authority, '_marketing_backend'):
                    from controlled.marketing_service import MarketingBackend
                    self.authority._marketing_backend = MarketingBackend(self.authority)
                self._backend = self.authority._marketing_backend
        return self._backend

    def start(self):
        if self._thread and self._thread.is_alive():
            return self
        self._thread = threading.Thread(target=self._loop, name='marketing-auto', daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread and thread.is_alive():
            thread.join(timeout=2)

    def _loop(self):
        while not self._stop.wait(5):
            try:
                self.tick()
            except Exception:
                LOG.warning('Automatic acquisition tick failed', exc_info=True)
            # Company-wide contact emails can only be read one customer at a
            # time; advance a small, rate-limited batch alongside the existing
            # loop so the dedup index warms up without touching request paths.
            try:
                from controlled.contact_email_index import shared_index
                shared_index(self.authority.data).refresh_step()
            except Exception:
                LOG.warning('Contact email index refresh failed', exc_info=True)

    # -- accounts -------------------------------------------------------
    def accounts(self):
        from core import auth

        result = []
        for user in auth.load_users():
            try:
                effective = self.authority.departments.apply(user) if getattr(self.authority, 'department_access', False) else user
            except (OSError, ValueError):
                continue
            if policy.eligible(effective):
                result.append(effective)
        return result

    @staticmethod
    def directory(user):
        name = str(user.get('username') or '').strip().casefold()
        return hashlib.sha256(name.encode()).hexdigest()

    # -- state ----------------------------------------------------------
    def state_path(self, user):
        return self.authority.data / 'marketing' / self.directory(user)

    def state(self, user):
        return policy.load_state(self.state_path(user))

    def toggle(self, user, enabled):
        if not policy.eligible(user):
            raise ValueError('自动获客仅对国际商务部已启用的业务账号开放。')
        if not isinstance(enabled, bool):
            raise ValueError('开关状态无效。')
        state = self.state(user)
        state['enabled'] = enabled
        if not enabled:
            state['message'] = '业务员已关闭'
        return policy.save_state(self.state_path(user), state)

    def status(self, user):
        state = self.state(user)
        return {'eligible': policy.eligible(user), 'enabled': state['enabled'],
                'running': state['running'], 'progress': state['progress'],
                'added': state['added'], 'last_night': state['last_night'],
                'message': state['message'], 'summary': policy.night_status(state),
                'profile': state.get('profile') or {}, 'limit': policy.NIGHT_LIMIT,
                'start_hour': policy.START_HOUR}

    # -- one night ------------------------------------------------------
    def tick(self, now=None):
        moment = now or policy.now_shanghai(self.clock)
        for user in self.accounts():
            key = self.directory(user)
            with self._lock:
                if key in self._active:
                    continue
            state = self.state(user)
            if not state['enabled'] or not policy.due(moment, state):
                continue
            with self._lock:
                self._active.add(key)
            try:
                self.run_account(user, state)
            finally:
                with self._lock:
                    self._active.discard(key)

    def run_account(self, user, state=None):
        state = state or self.state(user)
        path = self.state_path(user)
        state['last_night'] = policy.night_of(policy.now_shanghai(self.clock)).isoformat()
        state['running'] = True
        state['added'] = 0
        state['message'] = ''
        state['progress'] = '准备今晚的随机客户画像…'
        policy.save_state(path, state)
        added = 0
        empty_rounds = 0
        try:
            service = self.backend().service_for(user)
            while added < policy.NIGHT_LIMIT:
                if self._stop.is_set():
                    state['message'] = '服务停止，今晚已中断'
                    break
                if self._manual_busy(service):
                    state['message'] = '业务员正在手动获客，今晚暂停'
                    break
                # A fresh random persona for every batch keeps the search plan new;
                # the hidden profile is overwritten by name, so it never piles up.
                profile = service.scope.automatic_profile(
                    policy.random_profile(self.rng, region=user.get('region')))
                service.save_profile(profile, policy.PROFILE_NAME)
                state['profile'] = {'regions': profile['regions'], 'countries': profile['countries'],
                                    'industries': profile['industries'], 'product_lines': profile['product_lines'],
                                    'summary': policy.profile_summary(profile)}
                before = set(service.leads)
                state['progress'] = '自动搜索客户 %d/%d…' % (added, policy.NIGHT_LIMIT)
                policy.save_state(path, state)
                try:
                    service.discover(profile, {'batch': min(policy.BATCH, policy.NIGHT_LIMIT - added),
                                               'searches': policy.SEARCHES, 'model': service.model})
                except ValueError as error:
                    text = str(error)
                    state['message'] = text if '配额' in text else '搜索未完成：'+text
                    break
                fresh = [identity for identity in service.leads if identity not in before]
                if not fresh:
                    # One empty batch can be a channel without a readable source page;
                    # a second empty persona means the market is exhausted tonight.
                    empty_rounds += 1
                    if empty_rounds >= 2:
                        state['message'] = '连续两轮没有新增客户，自动结束'
                        break
                    continue
                empty_rounds = 0
                added += len(fresh)
                state['added'] = added
                failed = 0
                for index, identity in enumerate(fresh, 1):
                    if self._stop.is_set():
                        break
                    name = (service.leads.get(identity) or {}).get('name') or identity
                    state['progress'] = '自动分析 %d/%d：%s' % (index, len(fresh), name)
                    policy.save_state(path, state)
                    try:
                        service.analyze(identity, lambda text, *_: None)
                    except Exception:
                        failed += 1
                        LOG.warning('Automatic analysis failed for %s', identity, exc_info=True)
                policy.save_state(path, state)
                if failed == len(fresh):
                    # A provider outage must not keep spending search budget all night.
                    state['message'] = '分析服务不可用，今晚自动结束'
                    break
                if added >= policy.NIGHT_LIMIT:
                    state['message'] = '已达今晚 %d 家上限' % policy.NIGHT_LIMIT
                    break
        except Exception as error:
            LOG.warning('Automatic acquisition failed for %s', user.get('username'), exc_info=True)
            state['message'] = '自动获客未完成：' + (str(error) if isinstance(error, ValueError) else '后台任务异常')
        finally:
            state['running'] = False
            state['added'] = added
            state['progress'] = ''
            policy.save_state(path, state)
        return state

    @staticmethod
    def _manual_busy(service):
        for task in service.store.tasks():
            if task.get('status') == '运行中':
                return True
        return False
