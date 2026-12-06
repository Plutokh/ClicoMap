"""Keep grounded input candidates while a calculator waits for a correction."""

import re

from .input_dependencies import merge_inputs


def evidenced_quotes(quotes, messages, carried=()):
    """Keep literal excerpts previously checked against user messages."""
    from .turn_scope import calculation_text

    authored = [turn['content'] for turn in messages if turn['role']=='user']
    operative = [(text,calculation_text(text)) for text in authored]
    return [quote for quote in dict.fromkeys(quotes) if quote
            and (quote in carried or any(quote in message and quote in request for message,request in operative))]


def with_evidence(text, quotes, messages, carried=(), *, reply_label=''):
    earlier = [quote for quote in dict.fromkeys(quotes) if quote and quote not in text]
    if evidenced_quotes(earlier,messages,carried)!=earlier:
        raise ValueError('보관한 입력의 원문을 확인할 수 없습니다. 적용할 조건을 다시 알려주세요.')
    return '\n'.join([*earlier,reply_label+text]) if earlier else text


def keep_edit_sources(draft,messages,carried=()):
    quotes = [item.get(name) for item in draft['operations'] for name in ('quote','amount_quote','keep_cost_period_quote')]
    quotes.extend(item.get(name) for item in draft.get('relative_bases',{}).values()
                  for name in ('quote','amount_quote','selection_quote'))
    quotes.extend(draft.get('field_answers',{}).values())
    draft['source_quotes'] = evidenced_quotes(quotes,messages,carried)


class SourceDraft:
    def __init__(self, previous, kind, active):
        self.seal = (previous.get('result') or {}).get('seal')
        pending = (previous.get('pending_recheck') or {}) if active else {}
        saved = pending.get('source_draft') or {}
        self.saved = saved if pending.get('origin') == kind and saved.get('seal') == self.seal else {}
        self.keys = tuple(pending.get('keys', ())) if not saved or self.saved else ()
        self.prompt = pending.get('prompt', '')
        self.messages = previous.get('messages', ())
        self.evidence = self.saved.get('source_quotes',())

    def prior_value(self, key, default):
        return next((item['value'] for item in self.saved.get('items', ()) if item['key'] == key), default)

    def choose_value(self, text):
        """Resolve a one-field conflict from its stored verbatim alternatives."""
        from .grounded_reply import limit_reference

        if len(self.keys) != 1:
            return None
        choices = self.saved.get('alternatives', {}).get(self.keys[0], ())
        position = limit_reference(text, len(choices), self.keys[0]) if choices else None
        if isinstance(position, int) and 1 <= position <= len(choices):
            selected = choices[position - 1]
            if evidenced_quotes((selected['quote'],), self.messages, self.evidence):
                return selected
        return None

    def same_region(self, incoming, previous, *, scope_reply=False):
        return (incoming is None or scope_reply and self.saved.get('unresolved_region')
                or self.prior_value('region',previous) in (None,incoming))

    def wait_for_region(self, state, items, issues, prompt):
        if not (items or issues):
            items = self.saved.get('items',[])
            issues = self.saved.get('issues',{})
            unresolved = self.saved.get('unresolved_region',False)
        else:
            unresolved = True
        return self.store(state,items,{**issues,'region':prompt},unresolved_region=unresolved)

    def combine(self, items, issues, *, same_scope, dependents=None):
        rows = {item['key']: item for item in self.saved.get('items', ())} if same_scope else {}
        open_issues = dict(self.saved.get('issues', {})) if same_scope else {}
        if dependents and rows:
            values = {key: row['value'] for key, row in rows.items()}
            edits = {item['key']: item['value'] for item in items}
            unresolved = object()
            kept = merge_inputs(values, {**edits, **dict.fromkeys(issues, unresolved)}, dependents)
            rows = {key: row for key, row in rows.items() if key in kept}
        for item in items:
            rows[item['key']] = item
            open_issues.pop(item['key'], None)
        for key, prompt in issues.items():
            rows.pop(key, None)
            open_issues[key] = prompt
        return list(rows.values()), open_issues

    def store(self, state, items, issues, **context):
        quotes = evidenced_quotes((item['quote'] for item in items),state['messages'],self.evidence)
        if 'region' in issues and self.saved.get('unresolved_region'):
            context.setdefault('unresolved_region',True)
        state['pending_recheck']['source_draft'] = dict(seal=self.seal,items=items,issues=issues,source_quotes=quotes,**context)
        return state

    def with_sources(self, text, items):
        return with_evidence(text,(item['quote'] for item in items),self.messages,self.evidence,reply_label='확인 답변: ')

    def keep_on_hold(self, state):
        if self.saved and (state.get('pending_recheck') or {}).get('keys') == list(self.keys):
            state['pending_recheck']['source_draft'] = self.saved
        return state


def flag_input(rows, issues, key, prompt):
    rows.pop(key, None)
    issues.setdefault(key, prompt)


def add_input(rows, issues, key, value, quote, label):
    """Keep conflicts limited to the input they affect."""
    if key in issues:
        return
    if key in rows and rows[key]['value'] != value:
        flag_input(rows, issues, key, f'{label}에 적용할 값 하나를 알려주세요.')
    else:
        rows[key] = dict(key=key, value=value, quote=quote, label=label)


def covers_packet(parts, quotes):
    """Let the typed intake handle the turn only when it recognizes every clause."""
    spans = [quote.strip(' ,，;·.!?') for quote in quotes]
    return bool(parts) and all(any(span and (span in part or part.rstrip('.!?') in span)
                                   for span in spans) for part in parts)


def numeric_replies(expression, text):
    from .dialogue_updates import _parts

    ending=r'(?:입니다|이에요|예요|이요|요|로요|로|이고|(?:으?로)\s*(?:하고|하되|적용하고|정하고))'
    pattern = re.compile(expression + rf'\s*(?:{ending})?[.!?]?', re.I)
    return [match for part in _parts(text) if (match := pattern.fullmatch(part))]
