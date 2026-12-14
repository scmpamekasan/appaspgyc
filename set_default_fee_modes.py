"""Set active fee modes for future transactions; preserve rate values and history.
Run from the application directory: python set_default_fee_modes.py --apply
"""
import argparse, json, os, shutil, tempfile
from datetime import datetime
from pathlib import Path

DEFAULT_OLD={'fee_spg_per_hari':350000,'fee_supervisi_per_hari':200000}
DEFAULT_NEW={'fee_spg_per_hari':450000,'fee_supervisi_per_hari':250000}

def update(root, apply=False):
    root=Path(root).resolve()
    paths=[root/'master_fee_spg_supervisi.json',root/'master_management_fee.json']
    payloads=[]
    for p in paths:
        if p.exists():
            data=json.loads(p.read_text(encoding='utf-8'))
            if not isinstance(data,dict): raise ValueError(f'{p.name}: JSON must be object')
        else:data={}
        if p==paths[0]:
            if 'fee_lama' not in data and 'fee_baru' not in data:
                old={k:data.get(k,v) for k,v in DEFAULT_OLD.items()}
                data={'fee_lama':old,'fee_baru':DEFAULT_NEW.copy()}
            data.setdefault('fee_lama',DEFAULT_OLD.copy())
            data.setdefault('fee_baru',DEFAULT_NEW.copy())
            for mode in ('fee_lama','fee_baru'):
                rates=data[mode]
                if not isinstance(rates,dict):raise ValueError(f'{mode} invalid')
                for key in DEFAULT_OLD:
                    val=rates.get(key)
                    if not isinstance(val,(int,float)) or isinstance(val,bool) or val<0:raise ValueError(f'{mode}.{key} invalid')
            data['mode']='lama'
        else:data['mode']='target_based'
        payloads.append((p,data))
    if not apply:return payloads
    backup_dir=root/('fee_config_backup_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    backup_dir.mkdir()
    for p,_ in payloads:
        if p.exists():shutil.copy2(p,backup_dir/p.name)
    try:
        for p,data in payloads:
            fd,tmp=tempfile.mkstemp(prefix='.fee-',dir=root)
            try:
                with os.fdopen(fd,'w',encoding='utf-8') as f:
                    json.dump(data,f,indent=2,ensure_ascii=False);f.flush();os.fsync(f.fileno())
                os.replace(tmp,p)
            finally:
                if os.path.exists(tmp):os.unlink(tmp)
    except BaseException:
        for p,_ in payloads:
            old=backup_dir/p.name
            if old.exists():shutil.copy2(old,p)
            else:p.unlink(missing_ok=True)
        raise
    return backup_dir

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--folder',default='.')
    args=parser.parse_args()
    result=update(args.folder,args.apply)
    print('APPLIED; backup:',result) if args.apply else print('PREVIEW:',[(p.name,d['mode']) for p,d in result])
