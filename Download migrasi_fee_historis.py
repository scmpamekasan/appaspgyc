"""Backfill snapshot fee historis; dry-run by default. Does not sync Supabase."""
import argparse
import hashlib
import os
import tempfile
from datetime import datetime
from pathlib import Path
import pandas as pd

RATES = {'Fee_SPG_Snapshot':350000,'Fee_Supervisi_Snapshot':200000,'Management_Fee_Mode_Snapshot':'target_based'}
EMPTY = {'','-','nan','none','null','<na>'}

def migrate(path, apply=False):
    path=Path(path).resolve()
    if not path.is_file(): raise FileNotFoundError(path)
    original=path.read_bytes()
    frame=pd.read_csv(path, dtype=str, keep_default_na=False, encoding='utf-8-sig')
    if not {'Waktu','Nama_SPG','Promotor','Jumlah_Bungkus'}.issubset(frame.columns):
        raise ValueError('Struktur CSV transaksi tidak sesuai; dibatalkan.')
    if frame.empty: return {'rows':0,'changed':0,'backup':None}
    parsed=pd.to_datetime(frame['Waktu'],errors='coerce',format='mixed')
    if parsed.isna().any(): raise ValueError(f'{parsed.isna().sum()} tanggal transaksi tidak valid; dibatalkan.')
    for col in RATES:
        if col not in frame:frame[col]=''
    if 'Fee_Snapshot_Source' not in frame:frame['Fee_Snapshot_Source']=''
    if 'Fee_Snapshot_Verified' not in frame:frame['Fee_Snapshot_Verified']=''
    changed=pd.Series(False,index=frame.index)
    for col,val in RATES.items():
        blank=frame[col].astype(str).str.strip().str.lower().isin(EMPTY)
        frame.loc[blank,col]=str(val)
        changed|=blank
    # Preserve existing values. Audit only rows actually modified.
    frame.loc[changed,'Fee_Snapshot_Source']='konfirmasi_tarif_historis_pengguna'
    frame.loc[changed,'Fee_Snapshot_Verified']='YA'
    result={'rows':len(frame),'changed':int(changed.sum()),'backup':None}
    if not apply or not changed.any():return result
    backup=path.with_name(path.name+'.before_fee_backfill_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.bak')
    with backup.open('xb') as f:
        f.write(original);f.flush();os.fsync(f.fileno())
    result['backup']=str(backup)
    fd,tmp=tempfile.mkstemp(prefix='.fee-migration-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8',newline='') as f:
            frame.to_csv(f,index=False);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    verify=pd.read_csv(path,dtype=str,keep_default_na=False)
    if len(verify)!=len(frame):raise RuntimeError('Verifikasi jumlah baris gagal; pulihkan dari backup.')
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--file',default='rekap_laporan_spg.csv')
    p.add_argument('--apply',action='store_true')
    a=p.parse_args()
    print(migrate(a.file,a.apply))
