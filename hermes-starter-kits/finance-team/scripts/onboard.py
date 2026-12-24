"""Interview a controller and prepare a draft. No access to approvals or live company writes."""
import json, tempfile, subprocess, sys, os, argparse, csv
from datetime import date, timedelta
from pathlib import Path
from decimal import Decimal
from import_reports import read, clean, require, money, day
from new_company import FILES, REGISTER, LOG, write
from forecast import week_ends

QUESTIONS=[
 ('company','What company name should appear on the dashboard? Confirm the balance date and that the reports are complete and in USD.'),
 ('checks','Are there any outstanding checks missing from the register? If complete, which forecast week should I use for clearing them?'),
 ('buffer','What cash balance do you want to keep available at all times?'),
 ('payroll','How much is each payroll run, when is the next one and how often does it repeat? Include only amounts outside AP.'),
 ('bills','What other payments outside AP should I include, such as rent, insurance or an unusual purchase? Give amounts and dates, or say none.'),
 ('collections','Can I use the payment history for these customers? Which customers should I treat differently, and by how many days after due?'),
 ('sales','How much cash per week do you expect from sales you have not invoiced yet? Exclude every open customer invoice.'),
 ('spend','What is your usual weekly spend after excluding bills, payroll and the other payments we listed?'),
 ('credit','Do you have a credit line? If so, what are the lender, limit, drawn amount, annual rate and key restrictions? I will keep this separate from cash.'),
]
def number(x,lo,hi):
    require(type(x) is int and lo<=x<=hi,f'Expected a whole number between {lo} and {hi}.')
    return x

def interview(folder,state):
    tables,mapping,files=read(folder,state.get('mapping'))
    a=state.get('answers',{})
    asof=tables['bank'][0]['statement_date']; ends=week_ends(date.fromisoformat(asof))
    def total(k,f):return sum((Decimal(r[f]) for r in tables[k]),Decimal(0))
    checks=tables.get('checks',[])
    pending=sum((Decimal(r['amount']) for r in checks if r['status']=='outstanding'),Decimal(0))
    bank=total('bank','closing_balance');gl=total('ledger','balance')
    require(bank-pending==gl,f'Cannot reconcile. Bank {bank}, outstanding checks {pending}, GL {gl}. Check the files before continuing.')
    for kind in ['ar','ap']:
        for r in tables[kind]:
            require(r['invoice_date']<=asof and r['invoice_date']<=r['due_date'],'Check invoice dates against the opening date.')
    require(all(r['issue_date']<=asof for r in checks),'Check dated after the opening date.')
    if 'files' in state:require(state.get('files')==files,'Reports changed. Start a new review before reusing answers.')
    state['files']=files
    report=dict(as_of=asof,bank=str(bank),outstanding=str(pending),ledger=str(gl),
                invoices=str(total('ar','amount')),bills=str(total('ap','amount')),
                counts={k:len(t) for k,t in tables.items()},mapping=mapping,
                history={r['customer']:r['avg_days_paid_after_due'] for r in tables.get('history',[])},
                customers=sorted(set(r['customer'] for r in tables['ar'])),answers=a)
    commitments=[];lags={};credit=None
    for key,prompt in QUESTIONS:
        if key not in a:
            return dict(report,next=key,question=prompt),None
        v=a[key]
        if key=='company':
            require(isinstance(v['name'],str) and clean(v['name']) and v['as_of']==asof and v['complete_usd'] is True,'Confirm company, date, USD and completeness.')
        elif key=='checks':
            require(v['complete'] is True,'Provide a complete check register or confirm no outstanding checks.')
            number(v['week'],1,13)
        elif key in ('buffer','sales','spend'):money(v)
        elif key in ('payroll','bills'):
            require(isinstance(v,list),'Use a list of scheduled payments.')
            for item in v:
                label=clean(item['name']);amt=money(item['amount']);when=date.fromisoformat(day(item['date']))
                require(label and asof<when.isoformat()<=ends[-1].isoformat(),'Use a payment date within the 13 weeks.')
                period=number(item.get('every_days',0),0,91)
                while when<=ends[-1]:
                    row=(label,amt,when.isoformat())
                    require(row not in commitments,'Repeated scheduled payment.')
                    commitments.append(row)
                    if not period:break
                    when+=timedelta(days=period)
        elif key=='collections':
            require(v.get('reviewed') is True,'Review collection assumptions first.')
            lags={k:int(n) for k,n in report['history'].items()}
            lags.update(v['overrides'])
            for customer in report['customers']:
                require(customer in lags,'Confirm days after due for '+customer)
            for customer,n in lags.items():
                require(clean(customer) and customer!='*' and ']' not in customer,'Invalid customer.')
                number(n,-365,365)
        elif key=='credit' and v is not None:
            credit=[clean(v['lender']),money(v['limit']),money(v['drawn']),money(v['rate_percent']),clean(v['terms'])]
            require(credit[0] and Decimal(credit[2])<=Decimal(credit[1]) and Decimal(credit[3])<=100,'Check facility details.')
    report.update(next='review',scheduled=commitments,collection_days=lags,through=ends[-1].isoformat())
    return report,(tables,ends,credit)

def prepare(dest,info,details,owner):
    tables,ends,credit=details;asof=info['as_of'];a=info['answers']
    co=dest/'company'/'my-company';ap=dest/'approvals'
    write(co/'company-profile.csv',['setting','value'],[['company_name',clean(a['company']['name'])],['as_of',asof],['data_note','Controller onboarding']])
    rows=[]
    for j,(label,amount,when) in enumerate(info['scheduled'],1):
        rows.append(dict(commitment_id=f'C-{j}',description=label,counterparty=label,category=label,amount=amount,
            amount_basis='estimate from Controller',cash_date=when,date_basis='Controller estimate',source_ref='Onboarding'))
    tables['commitments']=rows
    tables['policies']=[dict(parameter='minimum_cash_buffer',value=money(a['buffer']),unit='USD',source='Controller',effective_date=asof)]
    for r in tables['bank']:r.update(account_name=r['account_id'],source='Bank export')
    for kind,(name,headers) in zip(['bank','ledger','checks','ar','history','ap','commitments','policies'],FILES.items()):
        write(co/name.format(as_of=asof,period=asof[:7]),headers,[[r.get(h,'') for h in headers] for r in tables.get(kind,[])])
    if credit:
        lender,limit,drawn,rate,terms=credit
        write(co/'financing/credit-facility.csv','facility lender limit drawn rate_basis current_rate_percent rate_as_of unused_fee_percent terms source'.split(),
              [['Credit line',lender,limit,drawn,'Controller',rate,asof,'',terms,'Onboarding']])
    assumptions=[('customer_lag_days[*]','history'),('outstanding_check_clear_week',a['checks']['week'])]
    assumptions.extend((f'customer_lag_days[{c}]',n) for c,n in a['collections']['overrides'].items())
    for field,parameter in [('sales','weekly_new_sales_collections'),('spend','weekly_run_rate_spend')]:
        assumptions.append((parameter,f'{ends[0]}..{ends[-1]}:'+money(a[field])))
    write(ap/'assumption-register.csv',REGISTER,[[f'A-{i:02}',1,p,v,p,'Onboarding','approved',owner,date.today().isoformat(),'Initial review',''] for i,(p,v) in enumerate(assumptions,1)])
    write(ap/'approval-log.csv',LOG)
    (co/'onboarding.json').write_text(json.dumps(dict(info,reviewed_by=owner),indent=2),encoding='utf8')

def run(folder,draft,action,answer=None):
    require(not draft.is_symlink(),'Invalid draft location.')
    state=json.loads(draft.read_text(encoding='utf8')) if draft.exists() and action!='begin' else {}
    if action=='begin' and draft.exists():
        draft.unlink()
    if action=='map':
        require(not state.get('answers'),'Begin again before editing a mapping.')
        state.setdefault('mapping',{}).update(answer)
    if action=='answer':
        info,_=interview(folder,state)
        require(list(answer)==[info['next']] and info['next']!='review','Answer the current question only.')
        state.setdefault('answers',{}).update(answer)
    if action=='revise':
        require(len(answer)==1 and next(iter(answer)) in state['answers'],'Revise one existing answer.')
        state['answers'].update(answer)
    if action=='map':
        # Permit several column clarifications before a complete scan.
        draft.write_text(json.dumps(state),encoding='utf8')
    info,_=interview(folder,state)
    if action!='status':
        tmp=draft.with_suffix('.tmp')
        with tmp.open('x',encoding='utf8') as f:json.dump(state,f)
        tmp.replace(draft)
    return info

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['begin','map','answer','status','revise'])
    p.add_argument('value',nargs='?')
    args=p.parse_args()
    try:
        print(json.dumps(run(Path('/workspace/initial'),Path('/workspace/analyst/onboarding.json'),args.action,
                             json.loads(args.value) if args.value else None),indent=2))
    except Exception as exc:sys.exit('Stopped. '+str(exc))
