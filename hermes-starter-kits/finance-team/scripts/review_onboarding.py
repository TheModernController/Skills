"""Called only by the controller's isolated review container. No Google or model key."""
from onboard import *
import shutil

def review(folder,draft,out,ask=input):
    state=json.loads(draft.read_text(encoding='utf8'))
    require(state.get('files') and set(state.get('answers',{}))=={k for k,_ in QUESTIONS},'Complete the interview before approval.')
    info,details=interview(folder,state)
    require(details,'Finish the interview before approval.')
    require(not any(out.iterdir()),'Use an empty staging area.')
    print('Review the following against your source reports. No live records have changed.')
    a=info['answers']
    print(a['company']['name'],info['as_of'],'USD')
    print(f"Bank {info['bank']} less checks {info['outstanding']} = books {info['ledger']}")
    print(f"Open invoices {info['invoices']} | Open bills {info['bills']}")
    for source,rule in info['mapping'].items():
        print(source,'->',rule['report'],', '.join(f'{k}={v}' for k,v in rule['columns'].items()))
    print('Checks clear in week',a['checks']['week'],'| Cash floor',a['buffer'])
    for item in a['payroll']+a['bills']:
        print(item['name'],item['amount'],item['date'],'repeat interval in days',item.get('every_days',0))
    print('Collection days after due',info['collection_days'])
    print('Weekly extra collections',a['sales'],'| Other weekly spend',a['spend'],'through',info['through'])
    print('Credit facility',details[2] or 'none')
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        prepare(root,info,details,'PREVIEW ONLY')
        scripts=Path(__file__).resolve().parent
        def check(tool,*args):
            subprocess.run([sys.executable,str(scripts/tool),*map(str,args)],check=True)
        check('check_company.py','--kit',root,'--company','my-company')
        check('forecast.py','run','--company',root/'company/my-company','--approvals',root/'approvals','--workspace',root/'preview')
        result=next((root/'preview/runs').glob('*/weekly-values.csv'))
        print('Preview of the first forecast')
        with result.open(encoding='utf8') as f:
            balances=[Decimal(r['closing']) for r in csv.DictReader(f)]
        require(len(balances)==13,'Incomplete forecast.')
        print('Week 1 close',balances[0],'| Lowest close',min(balances),'| Week 13 close',balances[-1])
        owner=clean(ask('Your name for the approval record (Enter cancels): '))
        if not owner or ask('Approve these inputs and replace the practice forecast on the connected dashboard? Type APPROVE: ')!='APPROVE':
            print('Cancelled.');return False
        prepare(out,info,details,owner)
        shutil.copytree(result.parent,out/'preview')
        return True

if __name__=='__main__':
    try:ok=review(Path('/reports'),Path('/draft/onboarding.json'),Path('/stage'))
    except Exception as exc:sys.exit('Review stopped. '+str(exc))
    sys.exit(0 if ok else 2)
