"""Provider-independent guards for sport data. No network or credentials here."""
from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime


class RequestBudget:
    """Rolling minute budget with capacity reserved for explicit user actions.

    Never blindly retry on HTTP 429. Honor Retry-After or an unambiguous reset
    timestamp; without one, retry at most after a conservative pause.
    """
    def __init__(self, total=90, reserve=20, daily=None):
        self.total=max(1,int(total))
        self.background=max(1,self.total-min(max(0,int(reserve)),self.total-1))
        self.daily=max(1,int(daily)) if daily is not None else None
        self.day_calls=deque()
        self.calls=deque()
        self.until=0
        self.failures=0

    def allow(self, now, urgent=False):
        while self.calls and self.calls[0]<=now-60:
            self.calls.popleft()
        if self.daily is not None:
            while self.day_calls and self.day_calls[0]<=now-86400:self.day_calls.popleft()
            if len(self.day_calls)>=self.daily:
                self.until=max(self.until,self.day_calls[0]+86400)
        if now<self.until or len(self.calls)>=(self.total if urgent else self.background):return False
        self.calls.append(now)
        if self.daily is not None:self.day_calls.append(now)
        return True

    @staticmethod
    def _retry_after(value, now):
        try:return max(0,int(value))
        except (TypeError,ValueError):
            try:return max(0,int(parsedate_to_datetime(value).timestamp()-now))
            except (TypeError,ValueError,OverflowError):return 0

    def observe(self, status, headers, now):
        h={str(k).lower():str(v) for k,v in headers.items()}
        remaining=h.get('x-ratelimit-remaining',h.get('ratelimit-remaining'))
        if status==429 or remaining=='0':
            delay=self._retry_after(h.get('retry-after'),now)
            # X-RateLimit-Reset is accepted only as a plausible epoch timestamp.
            # RateLimit-Reset, where present, is a delay in seconds.
            try:
                epoch=int(h.get('x-ratelimit-reset','0'))
                if now<epoch<=now+7*86400:delay=max(delay,int(epoch-now))
                delta=int(h.get('ratelimit-reset','0'))
                if 0<delta<=7*86400:delay=max(delay,delta)
            except ValueError:pass
            self.until=max(self.until,now+max(60,delay or 300))
        elif status in (401,403):self.until=max(self.until,now+300)
        elif status>=500:
            self.unavailable(now)
        elif status==200:self.failures=0

    def unavailable(self,now):
        self.failures=min(self.failures+1,5)
        self.until=max(self.until,now+min(30,2**self.failures))


def timestamp(value):
    if not isinstance(value,str):return None
    try:
        d=datetime.fromisoformat(value.replace('Z','+00:00'))
        return int((d if d.tzinfo is not None else d.replace(tzinfo=timezone.utc)).timestamp())
    except (ValueError,OverflowError):return None


def score_pair(value):
    return isinstance(value,(list,tuple)) and len(value)==2 and all(type(n) is int and n>=0 for n in value)


def linked_game(event, game):
    """The two feeds have different IDs. Verify mapping AND the kickoff time.
    A minute of tolerance allows rounding of timestamps, not a rescheduled fixture.
    """
    if not isinstance(game,dict):return False
    when=timestamp(game.get('dateUtc'))
    if when is None or abs(when-event['t'])>60:return False
    mapping=(game.get('mappings') or {}).get('pari')
    ids=mapping if isinstance(mapping,list) else [mapping]
    mapped=any(str(v)==str(event['id']) for v in ids)
    if event.get('gid'):
        return str(game.get('id'))==str(event['gid']) and (not mapping or mapped)
    return mapped and str(game.get('id','')).isdigit()
