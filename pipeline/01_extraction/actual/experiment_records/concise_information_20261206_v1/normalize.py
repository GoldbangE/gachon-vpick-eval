"""Presentation-only wording changes. Source/verification stay outside the body."""
import re

TRANSCRIPT_PREFIX=re.compile(
    r'^(?:(?:사람|인간)이\s*(?:수정|보정|검수)한\s*)?'
    r'(?:(?:한|다른|별도|이어지는|이어서|다음|앞선|같은|첫\s*번째|두\s*번째)\s+)*'
    r'(?:(?:미검증|기존|해당|제공된)\s+)*전사'
    r'(?:\s*T\d+(?:[·,~～–-]T?\d+)*(?:\([^)]*\))?)?'
    r'(?:\s*(?:의\s*)?(?:첫|다음|다른|한|두|마지막|여러)\s*구간|\s*기록|\s*항목)?'
    r'(?:에는|에도|에서는|에서|에|상에는|상에|상|[:：])\s*')
OBS_PREFIX=re.compile(r'^(?:(?:기존|추가|원래|자동|이전|사람|인간|화면|프레임)\s*)+'
    r'(?:관찰|프레임\s*검토|검토|검수|자막\s*관찰)?\s*기록(?:의\s*자막\s*문구)?(?:상|에는|에|에서는|이\s*있다)?[ ,]*')
CAP_PREFIX=re.compile(r'^(?:(?:기존\s*(?:검수|사람\s*검토)에서\s*채택된|사람\s*검토로\s*채택된|인간이\s*채택한)\s*)?'
    r'(?:화면\s*)?(?:편집\s*)?자막(?:\s*기록)?(?:에는|에도|에|에서는|에서|은|는)\s*')

def sentences(text):
    """Do not split sentence punctuation inside literal quotations."""
    out=[];start=0;stack=[]
    pairs={'‘':'’','“':'”','「':'」','『':'』'}
    for i,ch in enumerate(text):
        if ch in pairs:stack.append(pairs[ch])
        elif stack and ch==stack[-1]:stack.pop()
        elif ch in ('\"',"'"):
            if ch=="'" and i and i+1<len(text) and text[i-1].isascii() and text[i-1].isalpha() and text[i+1].isascii() and text[i+1].isalpha():continue
            if stack and stack[-1]==ch:stack.pop()
            elif not stack:stack.append(ch)
        if ch in '.?!' and not stack and (i+1==len(text) or text[i+1].isspace()):
            s=text[start:i+1].strip()
            if s:out.append(s)
            start=i+1
    if text[start:].strip():out.append(text[start:].strip())
    return out

def indirect(payload,verb='말했다'):
    p=payload.strip().rstrip('.').strip()
    if not p:return ''
    if p.endswith(('라고','다고','냐고','자고')):return p+' '+verb+'.'
    for ending,replacement in [('라는','라고'),('다는','다고'),('냐는','냐고')]:
        if p.endswith(ending):return p[:-len(ending)]+replacement+' '+verb+'.'
    if p.endswith(('는지','인지')):
        return p+' '+('물었다' if verb=='물었다' else '언급했다')+'.'
    if p.endswith(('’',"'",'”','\"','」','』')):return p+'라고 '+verb+'.'
    # These are sentence-ending 다 forms, not an arbitrary noun such as 바다.
    if re.search(r'(?:있|없|했|됐|였|었|았|같|싶|않|좋|크|작|많|적|보인|나온|끝난|모른|알|된|온|간|한다|된다|이다|아니다)다$',p):
        return p[:-1]+'다고 '+verb+'.'
    return p+'라고 '+verb+'.'

def simplify_asr(p):
    p=p.strip()
    # Nominal descriptions of an utterance are not necessarily its literal words.
    # Keep those descriptions as descriptions rather than appending a quotation.
    for ending,verb in [('언급하는','언급했다'),('제안하는','제안했다'),('설명하는','설명했다'),('묻는','물었다')]:
        if re.fullmatch(r'.*'+ending+r'\s*(?:말|발언|내용|표현)?(?:이|가)?\s*(?:(?:기록되어|기록돼)\s*있다|있다|나온다|이어진다)[.]?',p):
            stem=re.sub(ending+r'\s*(?:말|발언|내용|표현)?(?:이|가)?\s*(?:(?:기록되어|기록돼)\s*있다|있다|나온다|이어진다)[.]?$','',p).strip()
            return stem+' '+verb+'.'
    # Remove an outer transcription report while preserving its proposition.
    patterns=[
        (r'^(.*?)라고\s*(?:기록되(?:어|었)|기록돼|전사되(?:어|었)|전사돼)\s*(?:있다|있었다|있음|있으며)?[.]?$',lambda m:indirect(m[1]+'라고')),
        (r'^(.*?)\s*말한\s*것으로\s*(?:기록되어|기록돼)\s*있다[.]?$',lambda m:indirect(m[1])),
        (r'^(.*?)\s*언급한\s*것으로\s*(?:기록되어|기록돼)\s*있다[.]?$',lambda m:m[1].strip()+' 언급했다.'),
        (r'^(.*?)\s*묻는\s*(?:말|질문|문장|내용)(?:이|가)?\s*(?:기록되어|기록돼|남아)\s*있다[.]?$',lambda m:m[1].strip()+' 물었다.'),
        (r'^(.*?)\s*언급한\s*(?:말|내용)(?:이|가)?\s*(?:기록되어|기록돼|남아)\s*있다[.]?$',lambda m:m[1].strip()+' 언급했다.'),
        (r'^(.*?)\s*소개하는\s*(?:말|표현)(?:이|가)?\s*(?:기록되어|기록돼)\s*있다[.]?$',lambda m:m[1].strip()+' 소개했다.'),
        (r'^(.*?)\s*(말하는|설명하는|언급하는|답하는|사과하는|요청하는|시작하는|부탁하는|반박하는|추측하는|하는)\s*(?:말|발언|구절|문장|표현|내용)(?:이|가)?\s*(?:기록되어|기록돼)\s*있다[.]?$',
            lambda m:m[1].strip()+' '+{'말하는':'말했다','설명하는':'설명했다','언급하는':'언급했다','답하는':'답했다','사과하는':'사과했다','요청하는':'요청했다','시작하는':'시작했다','부탁하는':'부탁했다','반박하는':'반박했다','추측하는':'추측했다','하는':'했다'}[m[2]]+'.'),
        (r'^(.*?)\s*(?:취지의\s*)?(?:말|발언|문장|문구|구절|표현|내용|이야기|비교|답변)(?:이|가|도)?\s*(?:기록되어|기록돼|기재되어|기재돼|남아)\s*있다[.]?$',lambda m:reported(m[1])),
        (r'^(.*?)\s*(?:화자의\s*)?설명(?:이|도)?\s*(?:기록되어|기록돼)\s*있다[.]?$',lambda m:indirect(m[1],'설명했다')),
        (r'^(.*?)\s*주장(?:이|도)?\s*(?:기록되어|기록돼)\s*있다[.]?$',lambda m:indirect(m[1],'주장했다')),
        (r'^(.*?)\s*질문(?:이|도)?\s*(?:기록되어|기록돼)\s*있다[.]?$',lambda m:indirect(m[1],'물었다')),
        (r'^(.*?)\s*(?:의견|생각|추측|결론|평가)(?:이|가)?\s*(?:기록되어|기록돼)\s*있다[.]?$',lambda m:indirect(m[1],'말했다')),
        (r'^(.*?)\s*(?:기록되어|기록돼|기재되어|기재돼)\s*있다[.]?$',lambda m:reported(m[1])),
        (r'^(.*?)\s*(?:말|발언|문장|문구|표현|내용)(?:이|가)?\s*(?:나온다|있다|이어진다|시작된다|남아 있다)[.]?$',lambda m:reported(m[1])),
    ]
    for pattern,fn in patterns:
        m=re.match(pattern,p)
        if m:
            body=fn(m)
            # A nested report ("X가 말했다고 말했다") can be meaningful.
            # Do not collapse it into an assertion about X's actual statement.
            return body
    # These forms name the kind of speech without specifying its words.
    for token,verb in [('감사 인사','감사 인사를 했다'),('인사말','인사했다'),('인사','인사했다'),('짧은 응답','짧게 응답했다'),('짧은 감탄','짧게 감탄했다')]:
        if re.fullmatch(re.escape(token)+r'(?:가|이|도)?\s*(?:기록되어|기록돼|전사되어|전사돼)\s*있다[.]?',p):return verb+'.'
    # The residual remains a statement about speech, not an asserted world fact.
    p=re.sub(r'\s*(?:기록되어|기록돼|전사되어|전사돼)\s*있다[.]?$','',p).strip()
    p=re.sub(r'\s*전사(?:된다|되었다|됐다|다)[.]?$','',p).strip()
    return reported(p) if p else ''

def reported(p):
    p=p.strip().rstrip('.').strip()
    # Remove a grammatical subject particle after a literal quote.
    p=re.sub(r'([’”\"\'])\s*(?:이|가)$',r'\1',p)
    # These describe a speech act instead of providing a directly quotable clause.
    if re.search(r'(?:하는|한|늘인|보이는|미완성|불완전)(?:\s*(?:취지의|형태의))?$',p):
        return '발언: '+p+'.'
    if re.search(r'(?:언급|적혀|표기|기록|전사|불확실|확정할 수)',p) and not p.endswith(('라고','다고','라는','다는','’','”',"'",'"')):
        return '발언 기록: '+p+'.'
    # A nominal fragment cannot safely be turned into a quoted proposition.
    if not (p.endswith(('라고','다고','냐고','자고','라는','다는','냐는','는지','인지','’','”',"'",'"'))
            or re.search(r'(?:있|없|했|됐|였|었|았|같|싶|않|보인|나온|모른|된|온|간)다$',p)):
        return '발언: '+p+'.'
    return indirect(p)

def observation(p):
    p=p.strip()
    p=re.sub(r'\s*(?:라고|고)\s*(?:기록되(?:어|었)|기록돼|기술되어|적혀)\s*(?:있다|있었다)[.]?$','',p).strip()
    p=re.sub(r'\s*(?:기록되어|기록돼|기술되어|적혀)\s*있다[.]?$','',p).strip()
    if p.endswith('고') and p[:-1].endswith('다'):p=p[:-1]
    return p.rstrip('.')+'.' if p else ''

def caption(p):
    p=p.strip()
    p=re.sub(r'\s*(?:적혀\s*있다|적힌 것으로 기록되어 있다|적혀 있다고 기록되어 있다|적혀 있다고 기술되어 있다|나온다고 기록되어 있다)[.]?$',' 표시됐다.',p)
    p=re.sub(r'\s*나타난다[.]?$',' 표시됐다.',p)
    return p.strip()

def normalize(text,kind=None,source_quote=None):
    if text is None:return None,[],[]
    notes=[];changes=[];output=[]
    for sentence in sentences(text):
        old=sentence;s=sentence
        # This is diagnostic prose, not the content of a person's statement.
        if re.match(r'^(?:해당\s*)?(?:미검증\s*)?전사(?:는|의|와|에는|에)',s) and re.search(r'자막.{0,50}(?:다르|충돌|불일치)|(?:다른 표현|표기|오인식|불명확|불완전|미검증 상태|검증되지|확정할 수|원음)',s):
            notes.append(s);changes.append(dict(before=old,after=None,reason='source_diagnostic_to_metadata'));continue
        # Timing / speaker / source agreement diagnostics belong with verification.
        if re.match(r'^(?:이는|이 표현이|실제 발언의|발언의 정확한|발화 시점의|이 전사 구간은|전사 범위는|두 번째 전사 구간은)',s) and re.search(r'확인|확정|core|코어|구간|범위|이어진다',s):
            notes.append(s);changes.append(dict(before=old,after=None,reason='verification_note_to_metadata'));continue
        # Common suffix form: "...라는 내용이 미검증 전사에 있다."
        tail=re.match(r'^(.*?)\s*(?:미검증\s*|기존\s*)?전사(?:에|에는)\s*(?:기록되어\s*있다|있다|나온다|이어진다)[.]?$',s)
        if tail:
            payload=tail[1].strip()
            if re.search(r'(?:발언|내용|말|질문|답변)(?:이|가)$',payload):
                payload=re.sub(r'\s*(?:발언|내용|말|질문|답변)(?:이|가)$','',payload)
                s=reported(payload)
            else:s='발언: '+payload.rstrip('.')+'.'
            reason='transcript_suffix_to_source_metadata'
            if s!=old:changes.append(dict(before=old,after=s,reason=reason))
            output.append(s);continue
        # Source location is retained in original_content, not treated as spoken words.
        timeprefix=re.match(r'^\d+(?:\.\d+)?(?:[~～–-]\d+(?:\.\d+)?)?초(?:의|\s*구간의)?\s*',s)
        if timeprefix and TRANSCRIPT_PREFIX.match(s[timeprefix.end():]):
            notes.append(timeprefix[0].strip());s=s[timeprefix.end():]
        prefix=TRANSCRIPT_PREFIX.match(s)
        if prefix:
            payload=s[prefix.end():]
            if kind in ('relation','scene','person'):
                s=observation(payload)
            elif re.fullmatch(r'(?:같은|동일한?|다음|이전)\s*(?:말|문구|표현|내용|문장)(?:이|가|도)?\s*(?:[\d.~～– -]+초\s*(?:구간|범위)?(?:에|로)?\s*)?(?:기록되어|기록돼|기재돼)\s*있다[.]?',payload) and source_quote:
                s='‘'+source_quote.strip()+'’라고 말했다.'
            else:s=simplify_asr(payload)
            reason='transcript_wrapper_to_source_metadata'
        else:
            prefix=re.match(r'^기존\s*자동\s*자막\s*관찰(?:에는|에|에서는)\s*',s) or OBS_PREFIX.match(s)
            if prefix:
                inner=s[prefix.end():]
                cap=CAP_PREFIX.match(inner)
                if cap:inner=inner[cap.end():]
                elif kind=='onscreen_text':inner=re.sub(r'^화면(?:에는|에)\s*','',inner)
                s=observation(inner)
                if kind=='onscreen_text':s=caption(s)
                reason='observation_wrapper_to_source_metadata'
            else:
                prefix=CAP_PREFIX.match(s)
                if prefix and re.search(r'적혀|기록|표시|나타난|나온',s):
                    s=caption(s[prefix.end():]);reason='caption_wrapper_to_source_metadata'
                else:
                    # Passive transcription suffixes on otherwise concise speech.
                    s=re.sub(r'라는\s*(말|발언)이\s*전사되어\s*있다[.]?$',r'라고 말했다.',s)
                    s=re.sub(r'다는\s*(말|발언)이\s*전사되어\s*있다[.]?$',r'다고 말했다.',s)
                    s=re.sub(r'라고\s*전사되어\s*있다[.]?$','라고 말했다.',s)
                    s=re.sub(r'라는\s*발언이\s*전사된다[.]?$','라고 말했다.',s)
                    s=re.sub(r'다는\s*기존\s*관찰\s*기록이\s*있다[.]?$','다.',s)
                    reason='passive_transcription_wrapper'
        # Complex mixed sentences are shortened conservatively; they are not
        # reinterpreted as a literal utterance or a verified real-world fact.
        s=s.replace('미검증 전사','전사')
        if kind in ('observed_description','onscreen_text') and re.search(r'(?:기록돼|기록되어|기술되어)\s*있다[.]?$',s):
            s=observation(s)
            if kind=='onscreen_text':s=caption(s)
        if s and s!=old:changes.append(dict(before=old,after=s,reason=reason))
        if s:output.append(s)
    result=' '.join(output)
    if not result and text.strip():
        result='출처 간 표현 차이가 있다.'
    return result,notes,changes
