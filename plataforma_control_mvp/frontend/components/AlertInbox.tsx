'use client';
import {useCallback, useEffect, useState} from 'react';
import {AlertTriangle, ArrowRight, BellRing, Check, RefreshCcw} from 'lucide-react';
import {api, dateFmt, pretty, kindLabel, Control} from '@/lib/api';

type InboxItem = {id: string; control_id: string; control_title: string; kind: Control['kind'];
 metric_label: string; operator: string; threshold: number; observed_value: number; severity: string;
 opened_at: string; acknowledged_at: string | null};
type InboxResult = {items: InboxItem[]; unacknowledged_total: number};
const signs: Record<string,string> = {gt:'>', gte:'≥', lt:'<', lte:'≤'};

export function AlertInbox({openControl, notifyCount}: {openControl: (cid:string)=>void; notifyCount:(n:number)=>void}) {
  const [data, setData] = useState<InboxResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const load = useCallback(async()=>{
    try {const result = await api<InboxResult>('/alerts');setData(result);notifyCount(result.unacknowledged_total);setError('');}
    catch(e) {setError((e as Error).message);}
  }, [notifyCount]);
  useEffect(()=>{void load();},[load]);
  async function acknowledge(item:InboxItem){
    setBusy(true);
    try {await api(`/controls/${item.control_id}/alerts/${item.id}/acknowledge`, {method:'POST'}); await load();}
    catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  return <>
    <div className="page-head"><div><div className="eyebrow navy">SEGUIMIENTO OPERATIVO</div><h1>Centro de avisos<span className="period">.</span></h1><p>Condiciones activas de tus controles. Los avisos no modifican registros de Odoo.</p></div><button type="button" className="button secondary" onClick={()=>void load()}><RefreshCcw size={16}/> Actualizar</button></div>
    <div className="inbox-summary"><BellRing size={20}/><strong>{data?.unacknowledged_total || 0} avisos pendientes de revisar</strong><span>Hasta 100 avisos activos recientes</span></div>
    {error && <p role="alert" className="alert-error">{error}</p>}
    {data?.items.length ? <div className="inbox-list">{data.items.map(item=><div className={`inbox-item ${item.severity}`} key={item.id}>
      <AlertTriangle size={21}/><div className="inbox-content"><small>{kindLabel(item.kind)} · {item.control_title}</small><h3>{item.metric_label}: {pretty(item.observed_value)}</h3>
        <p>Umbral {signs[item.operator]} {pretty(item.threshold)} · Desde {dateFmt(item.opened_at)} · {item.acknowledged_at ? 'Visto' : 'Sin revisar'}</p></div>
      <div className="inbox-actions"><button type="button" className="button secondary" onClick={()=>openControl(item.control_id)}>Abrir control <ArrowRight size={14}/></button>
        {!item.acknowledged_at && <button type="button" disabled={busy} className="button secondary" onClick={()=>acknowledge(item)}><Check size={14}/> Visto</button>}
      </div></div>)}</div> : <div className="empty-state compact"><BellRing size={33}/><h3>Sin avisos activos</h3><p>Configura reglas dentro de tus controles y se evaluarán al sincronizar.</p></div>}
  </>;
}
