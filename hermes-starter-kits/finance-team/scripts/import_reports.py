"""Read flat, values-only accounting exports. Refuse ambiguous sheets and totals."""
import csv, re, hashlib, io, zipfile
from decimal import Decimal
from datetime import datetime, date
from pathlib import Path
from openpyxl import load_workbook

FIELDS = {
    'bank':'account_id closing_balance statement_date',
    'ledger':'bank_account_id gl_account balance',
    'ar':'customer invoice invoice_date due_date amount',
    'ap':'vendor invoice invoice_date due_date amount',
    'checks':'check_no issue_date payee amount status',
    'history':'customer avg_days_paid_after_due',
    'transactions':'account_id date description amount',
}
ALIASES = {
 'account_id':'account id|bank account|bank account id|account number|account no',
 'bank_account_id':'bank account id|account id|bank account|account number|account no',
 'closing_balance':'closing balance|ending balance|bank balance|statement balance',
 'statement_date':'statement date|balance date|as of|as of date',
 'gl_account':'gl account|gl code|ledger account|account code|general ledger account',
 'balance':'balance|gl balance|book balance|cash balance|gl cash balance',
 'customer':'customer|client|customer name|client name',
 'vendor':'vendor|supplier|supplier name|vendor name',
 'invoice':'invoice|invoice number|invoice no|bill no|bill number|document number|bill',
 'invoice_date':'invoice date|bill date|document date|date',
 'due_date':'due date|due|payment due date',
 'amount':'amount|open amount|balance due|open balance|outstanding|remaining balance|unpaid amount',
 'check_no':'check no|check number|cheque number|cheque no',
 'issue_date':'issue date|check date|cheque date|date',
 'payee':'payee|name|paid to','status':'status|check status',
 'avg_days_paid_after_due':'avg days paid after due|average days late|days past due on average|avg days late',
 'date':'date|transaction date|posting date','description':'description|memo|details',
}
def require(test,msg):
    if not test: raise ValueError(msg)

def norm(s):
    return ' '.join(re.findall('[a-z0-9]+',s.lower().replace('#',' number ')))

def clean(s):
    if isinstance(s,datetime):return s.date().isoformat()
    s='' if s is None else str(s).strip()
    require(len(s)<=180 and all(ch.isprintable() for ch in s) and not s.startswith(('=','+','@'))
            and (not s.startswith('-') or re.fullmatch(r'-[0-9,.]+',s)), 'Unexpected formula or invalid text. Export plain values.')
    return s

def money(s,signed=False):
    s=str(s).strip().replace('$','')
    require(re.fullmatch(r'-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?',s),'Use amounts with up to two decimal places.')
    x=Decimal(s.replace(',',''))
    require(abs(x)<10**13 and (signed or x>=0),'Negative or unusually large amount. Review credits separately.')
    return f'{x:.2f}'

def day(s):
    for fmt in ['%Y-%m-%d','%m/%d/%Y']:
        try:return datetime.strptime(str(s),fmt).date().isoformat()
        except ValueError:pass
    raise ValueError('Expected YYYY-MM-DD or a US MM/DD/YYYY date.')

def rows(data,xlsx):
    if not xlsx:
        yield '',csv.reader(io.StringIO(data.decode('utf-8-sig')),strict=True)
        return
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        require(sum(i.file_size for i in z.infolist())<=60_000_000,'Workbook too large. Export CSV instead.')
    wb=load_workbook(io.BytesIO(data),read_only=True,data_only=False,keep_links=False)
    try:
        for sheet in wb:
            require(sheet.sheet_state=='visible' and (sheet.max_column or 0)<=150 and (sheet.max_row or 0)<=50001,
                    'Export only visible report tabs, up to 50,000 rows and 150 columns.')
            yield clean(sheet.title),sheet.values
    finally:wb.close()

def read(folder, overrides=None, weekly=False):
    tables={}; maps={}; files={}; overrides=overrides or {}
    for p in sorted(folder.iterdir()):
        if weekly and p.name=='READY':continue
        name=clean(p.name)
        require(p.is_file() and not p.is_symlink() and p.suffix.lower() in ('.csv','.xlsx'),
                'Use only CSV or XLSX files in the reports folder.')
        require(p.stat().st_size<15_000_000 and len(files)<15,'Reduce the size or number of reports.')
        data=p.read_bytes();files[name]=hashlib.sha256(data).hexdigest()
        for tab,it in rows(data,p.suffix.lower()=='.xlsx'):
            key=name+(' / '+tab if tab else '')
            header=[clean(x) for x in next(it,[])]
            require(header and all(header) and len(set(header))==len(header),key+' needs unique headings on row 1.')
            options={}
            for kind,fields in FIELDS.items():
                rule=overrides.get(key,{})
                if rule and rule['report']!=kind:continue
                mapping={}
                for field in fields.split():
                    manual=rule.get('columns',{}).get(field)
                    hits=[h for h in header if (h==manual if manual else norm(h) in ALIASES[field].split('|'))]
                    if len(hits)!=1:break
                    mapping[field]=hits[0]
                else:
                    if len(set(mapping.values()))==len(mapping):options[kind]=mapping
            require(len(options)==1,f'{key}: confirm the report and missing or ambiguous columns. Headings: {header}')
            kind,mapping=next(iter(options.items()))
            require(kind not in tables,'Combine repeated '+kind+' reports into one table.')
            require((kind!='transactions' or weekly) and (kind!='history' or not weekly),
                    'Use bank transactions for weekly updates only. Payment history belongs in the initial folder.')
            for opt in ['account_name','reference','type','cleared_date','note','bank','account_last4']:
                hits=[h for h in header if norm(h)==norm(opt)]
                if len(hits)==1 and hits[0] not in mapping.values():mapping[opt]=hits[0]
            maps[key]=dict(report=kind,columns=mapping)
            table=tables[kind]=[];seen=set()
            for number,values in enumerate(it,2):
                if all(x is None or x=='' for x in values):continue
                try:
                    require(number<=50001 and len(values)==len(header),'Unexpected row size.')
                    require(not any(str(x).startswith('=') for x in values),'Save formula results as values.')
                    entry=dict(zip(header,values))
                    row={f:clean(entry[h]) for f,h in mapping.items()}
                    require(all(row[f] for f in FIELDS[kind].split()),'Missing required value.')
                    require(not any(re.search(r'^(?:grand total|total|subtotal)\b',str(v).strip(),re.I) for v in values),
                            'Remove totals and subtotals.')
                    for f,v in list(row.items()):
                        if f in ('balance','closing_balance','amount'):row[f]=money(v,kind=='transactions')
                        if f.endswith('date') and v:row[f]=day(v)
                        if f=='avg_days_paid_after_due':row[f]=str(int(v))
                    if kind=='checks':
                        row['status']=row['status'].lower()
                        require(row['status'] in ('cleared','outstanding'),'Confirm check status.')
                    identity=tuple(row[f] for f in {'bank':['account_id'],'ledger':['bank_account_id'],
                        'ar':['invoice'],'ap':['vendor','invoice'],'history':['customer'],'checks':['check_no'],
                        'transactions':list(row)}[kind])
                    require(identity not in seen,'Duplicate identifier or transaction. Review the source.')
                    seen.add(identity);table.append(row)
                except ValueError as e:raise ValueError(f'{key}, row {number}: {e}') from e
    required={'bank','ledger','ar','ap'}|({'transactions'} if weekly else set())
    require(not required-tables.keys(),'Missing reports: '+', '.join(sorted(required-tables.keys())))
    require(tables['bank'] and tables['ledger'],'Bank and ledger must contain balances.')
    require({r['account_id'] for r in tables['bank']}=={r['bank_account_id'] for r in tables['ledger']},
            'Bank and ledger account IDs must match.')
    require(len({r['statement_date'] for r in tables['bank']})==1,'Use one bank statement date.')
    return tables,maps,files
