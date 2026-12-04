"""Encerramento oficial: cinco artes aprovadas em 04/12/2026, dados reais e recibos independentes."""
from __future__ import annotations
import os,json,hashlib,re,math
from pathlib import Path
from datetime import datetime,timezone
from collections import defaultdict,Counter
from PIL import Image,ImageDraw
import requests
import publicar_cards_oficiais_2026 as core
import publicar_mitou_rodada as base

ASSETS=Path("assets/cards_aprovados/2026-12-04")
FLAGS=Path("data/flags")
OUT=Path("output")
TYPES=("ECONOMICO","INTERMEDIARIO","PONTUACAO")
NAMES={"ECONOMICO":"Econômico","INTERMEDIARIO":"Intermediário","PONTUACAO":"Pontuação"}
POS=("GOL","LAT","ZAG","MEI","ATA","TEC")
LABELS=("GOLEIROS","LATERAIS","ZAGUEIROS","MEIAS","ATACANTES","TÉCNICOS")
SCHEMES=[(0,3,4,3),(0,3,5,2),(2,2,3,3),(2,2,4,2),(2,2,5,1),(2,3,3,2),(2,3,4,1)]
def n(v): return core.n(v)
def integer(v): return core.integer(v)
def num(v): return f"{v:,.2f}".replace(",","@").replace(".",",").replace("@",".")
def typ(v): return base.norm(v).replace("TIME_","")
def read(tab,last,year):
    matrix=base.sheets_service().spreadsheets().values().get(spreadsheetId=base.PLANILHA_ID,range=f"'{tab}'!A:{last}",valueRenderOption="UNFORMATTED_VALUE").execute().get("values",[])
    if not matrix: raise ValueError("Sem dados: "+tab)
    keys=[base.norm(x) for x in matrix[0]]
    if "ANO" not in keys: raise ValueError("ANO ausente: "+tab)
    out=[]
    for row in matrix[1:]:
        d=dict(zip(keys,row))
        if str(d.get("ANO")) in (str(year),str(float(year))): out.append(d)
    return out
def status():
    q=requests.get("https://api.cartola.globo.com/mercado/status",timeout=45)
    q.raise_for_status(); d=q.json()
    if integer(d["status_mercado"])!=6 or d.get("game_over") is not True or d.get("bola_rolando") is not False: return None
    year=integer(d["temporada"]); r=integer(d["rodada_atual"])
    return (year,r) if r==integer(d["rodada_final"]) else None
def team_history(year,r):
    teams={}
    for d in read("HIST_TIMES","M",year):
        t=typ(d.get("TIPO_TIME")); rd=integer(d["RODADA"])
        if t in TYPES and 1<=rd<=r: teams[(rd,t)]=d
    if set(teams)!={(rd,t) for rd in range(1,r+1) for t in TYPES}: raise ValueError("HIST_TIMES não cobre todos os times/rodadas")
    return teams
def market_history(year,r):
    out={}
    for d in read("HIST_ATLETAS_API","N",year):
        try:
            rd=integer(d["RODADA"]); aid=integer(d["ATLETA_ID"]); points=n(d["PONTOS"])
        except (KeyError,ValueError,TypeError): continue
        if rd<=r: out[(rd,aid)]=points
    return out
def score_round(r,market):
    # API pontuados may be keyed by athlete id; preserve that id.
    q=requests.get(f"https://api.cartola.globo.com/atletas/pontuados/{r}",timeout=45)
    q.raise_for_status(); payload=q.json(); raw=payload.get("atletas",{})
    if not raw: raise ValueError(f"API pontuados R{r} vazia")
    result={}
    for key,v in (raw.items() if isinstance(raw,dict) else enumerate(raw)):
        if not isinstance(v,dict): continue
        try: result[integer(v.get("atleta_id") or v.get("id") or key)]=n(v.get("pontuacao",v.get("pontos")))
        except (ValueError,TypeError): continue
    if len(result)<100: raise ValueError(f"API R{r} incompleta")
    return result
def annual_rank(year,r,teams,market):
    # Only starters from the three simple suggestions. A captain's 1.5x
    # is a team bonus, never an individual ranking advantage.
    samples=defaultdict(list); info={}
    for d in read("HIST_JOGADORES","S",year):
        t=typ(d.get("ORIGEM")); rd=integer(d["RODADA"])
        if t not in TYPES or not 1<=rd<=r or base.norm(d.get("STATUS"))=="RESERVA": continue
        aid=integer(d["ATLETA_ID"]); pos=base.norm(d["POS"]); name=str(d["APELIDO"])
        if pos not in POS or not name: raise ValueError("Atleta sem posição/nome")
        val=d.get("PONTOS"); captain=base.limpar_capitao(teams[(rd,t)].get("CAPITAO_SUGERIDO"))
        iscap=base.norm(captain)==base.norm(name)
        samples[(rd,aid)].append((val,iscap))
        info[(rd,aid)]=(name,pos)
    if {k[0] for k in samples}!=set(range(1,r+1)): raise ValueError("HIST_JOGADORES não cobre a temporada")
    totals={}; unresolved=[]; recovered={}; fallback=0
    for (rd,aid),vals in sorted(samples.items()):
        pts=market.get((rd,aid))
        if pts is None:
            normal=[n(v) for v,c in vals if v not in ("",None) and not c]
            capt=[n(v) for v,c in vals if v not in ("",None) and c]
            if normal and max(normal)-min(normal)<0.01 and all(abs(c-normal[0])<0.01 or abs(c-normal[0]*1.5)<0.01 for c in capt):
                pts=normal[0]; fallback+=1
            else:
                if rd not in recovered:
                    try: recovered[rd]=score_round(rd,market)
                    except Exception: recovered[rd]=None
                official=recovered[rd]
                if official is not None: pts=official.get(aid,0.0)
        if pts is None:
            unresolved.append((rd,aid)); continue
        name,pos=info[(rd,aid)]
        a=totals.setdefault(aid,dict(id=aid,nome=name,pos=pos,pontos=0.,rodadas=0))
        a.update(nome=name,pos=pos); a["pontos"]+=pts; a["rodadas"]+=1
    if unresolved: raise ValueError("Pontuações anuais não verificadas: "+str(unresolved))
    ranks={p:[] for p in POS}
    for a in totals.values():
        a["pontos"]=round(a["pontos"],2); a["media"]=round(a["pontos"]/a["rodadas"],2); ranks[a["pos"]].append(a)
    for p in POS:
        ranks[p].sort(key=lambda a:(-a["pontos"],-a["media"],a["id"]))
        if len(ranks[p])<5: raise ValueError("Ranking incompleto "+p)
    print("Atleta/rodada únicos:",len(samples),"Histórico individual complementar:",fallback)
    return ranks
def best_selection(ranks):
    candidates=[]
    for lat,zag,mei,ata in SCHEMES:
        counts=(1,lat,zag,mei,ata,1)
        if any(len(ranks[p])<c for p,c in zip(POS,counts)): continue
        ps=[a for p,c in zip(POS,counts) for a in ranks[p][:c]]
        candidates.append((sum(a["pontos"] for a in ps),f"{lat+zag}-{mei}-{ata}",ps))
    return max(candidates,key=lambda x:x[0])
def approved(kind):
    manifest=json.loads((ASSETS/"manifest.json").read_text())
    d=next(x for x in manifest["cards"] if x["id"]==kind)
    p=Path(d["path"])
    if hashlib.sha256(p.read_bytes()).hexdigest()!=d["sha256"]: raise ValueError("Arte aprovada alterada")
    im=Image.open(p).convert("RGB")
    if im.size!=(d["width"],d["height"]): raise ValueError("Dimensão inválida")
    return im
def canvas(kind):
    src=approved(kind); w,h=src.size
    im=src.resize((w*3,h*3),Image.Resampling.LANCZOS); d=ImageDraw.Draw(im)
    def rect(box,fill): d.rectangle(tuple(round(x*3) for x in box),fill=fill)
    def text(box,value,size,fg=(250,250,250),bg=None):
        if bg is not None: rect(box,bg)
        x1,y1,x2,y2=[x*3 for x in box]; f=base.fnt(size*3,True); value=str(value)
        while size>6 and (d.textbbox((0,0),value,font=f)[2]>x2-x1-6 or d.textbbox((0,0),value,font=f)[3]>y2-y1):
            size-=1; f=base.fnt(size*3,True)
        d.text(((x1+x2)/2,(y1+y2)/2),value,font=f,fill=fg,anchor="mm")
    return im,d,rect,text
INK=(13,16,23); GOLD=(255,207,50); DARK=(12,12,14); WHITE=(250,250,250)
def render(kind,year,r,data):
    im,d,rect,txt=canvas(kind); w=im.width//3
    if kind in ("desempenho_times_rodada","desempenho_anual"):
        annual=kind=="desempenho_anual"
        txt((85,109 if not annual else 140,w-70,144 if not annual else 175),f"TEMPORADA {year}" if annual else f"RODADA {r}",27,GOLD,INK)
        y=193 if annual else 191
        if not annual: txt((45,157,w-45,184),f"Pontuação na rodada {r} — {year}",15,WHITE,INK)
        rect((25,y,w-25,394),INK)
        cols=[(36,212),(215,365),(367,w-36)]
        for i,label in enumerate(("TIME","PONTUAÇÃO TOTAL" if annual else "PONTOS","MÉDIA/RODADA" if annual else "VALORIZAÇÃO")): txt((cols[i][0],y+3,cols[i][1],y+30),label,15)
        for j,a in enumerate(data):
            yy=y+36+j*53; bg=[(255,211,83),(218,227,235),(232,192,150)][j]
            d.rounded_rectangle((33*3,yy*3,(w-33)*3,(yy+47)*3),radius=22,fill=bg)
            for i,value in enumerate((NAMES[a["tipo"]],num(a["pontos"]),num(a["media"]) if annual else ("+" if a["variacao"]>=0 else "")+"C$ "+num(a["variacao"]))):
                txt((cols[i][0],yy+2,cols[i][1],yy+44),value,22 if i!=2 else 17,DARK)
    elif kind=="top5_rodada":
        txt((39,59,w-31,113),f"TOP5 DA RODADA {r}",30,WHITE,INK)
        txt((39,117,w-31,149),f"Pontuação real das sugestões — {year}",14,WHITE,INK)
        rect((25,161,w-25,406),INK)
        # Six groups, 5 names each, preserving approved orange/black stadium frame.
        for j,p in enumerate(POS):
            x=29+(j%2)*225; y=165+(j//2)*79
            txt((x,y,x+218,y+15),LABELS[j],13,DARK,GOLD)
            for k,a in enumerate(data[p]):
                yy=y+16+k*12
                txt((x,yy,x+165,yy+12),f"{k+1}. {a['nome']}",9,WHITE)
                txt((x+166,yy,x+218,yy+12),num(a["pontos"]),10,GOLD)
    elif kind=="top5_ano":
        txt((220,99,w-210,151),f"TEMPORADA {year}",22,GOLD,INK)
        for j,p in enumerate(POS):
            x=25+(j%3)*250; y=174+(j//3)*180
            # Retain each original orange position heading, replace table only.
            rect((x+4,y+37,x+225,y+166),(247,246,240))
            for k,a in enumerate(data[p]):
                yy=y+39+k*25
                txt((x+7,yy,x+136,yy+24),f"{k+1}. {a['nome']}",14,DARK)
                txt((x+137,yy,x+222,yy+24),num(a["pontos"]),14,DARK)
        txt((30,548,w-30,574),"Pontos acumulados nas rodadas sugeridas • sem duplicidade",14,WHITE,INK)
    else:
        total,scheme,ps=data
        txt((125,98,650,138),f"PORTAL SIMONSPORTS — TEMPORADA {year}",20,WHITE,INK)
        txt((556,147,670,184),scheme,24,WHITE,INK)
        # Rebuild the pitch interior over the example lineup; keep stadium,
        # approved title, coach box, gold border and brand.
        poly=[(102,155),(532,155),(633,551),(17,551)]
        d.polygon([(x*3,y*3) for x,y in poly],fill=(22,112,32))
        for j in range(8):
            yy=160+j*47
            if j%2==0:
                left=101-(yy-155)*84/396; right=532+(yy-155)*101/396
                d.rectangle((round(left*3),yy*3,round(right*3),(yy+46)*3),fill=(30,132,40))
        d.line([(x*3,y*3) for x,y in [(102,155),(532,155),(633,551),(17,551),(102,155)]],fill=WHITE,width=5)
        d.line((64*3,348*3,582*3,348*3),fill=WHITE,width=4)
        d.ellipse((258*3,303*3,390*3,393*3),outline=WHITE,width=4)
        groups=[[a for a in ps if a["pos"] in pp] for pp in [("ATA",),("MEI",),("LAT","ZAG"),("GOL",)]]
        for j,group in enumerate(groups):
            yy=181+j*95; span=390+j*46; left=323-span/2
            for k,a in enumerate(group):
                cx=left+(k+.5)*span/len(group); width=min(116,span/len(group)-5)
                d.ellipse(((cx-13)*3,(yy-10)*3,(cx+13)*3,(yy+16)*3),fill=INK,outline=WHITE,width=4)
                d.rounded_rectangle(((cx-24)*3,(yy+13)*3,(cx+24)*3,(yy+35)*3),radius=12,fill=INK,outline=WHITE,width=3)
                txt((cx-width/2,yy+36,cx+width/2,yy+56),a["nome"],14,DARK,(248,246,234))
                txt((cx-width/2,yy+56,cx+width/2,yy+77),num(a["pontos"]),15,WHITE,INK)
        coach=next(a for a in ps if a["pos"]=="TEC")
        txt((605,371,723,403),coach["nome"],18,DARK,GOLD)
        txt((605,405,723,440),num(coach["pontos"]),20,WHITE,INK)
        txt((540,478,735,526),"TOTAL "+num(total),21,GOLD,INK)
    return im
def publish(kind,year,r,data,caption,annual=False):
    suffix=f"{year}" if annual else f"{year}_{r}"
    flag=FLAGS/f"{kind}_{suffix}.publicado.json"
    if core.confirmed(flag): print("Já publicado",kind); return
    # Respect older combined receipt when present.
    if not annual and year==2026 and core.confirmed(FLAGS/f"desempenho_rodada_{r}.publicado.json"): return
    im=render(kind,year,r,data); path=OUT/f"{kind}_{suffix}.png"; path.parent.mkdir(parents=True,exist_ok=True); im.save(path)
    if os.getenv("PREVIEW_ONLY")=="1": print("PREVIEW",path); return
    claim=FLAGS/f"{kind}_{suffix}.envio_pendente.json"
    if claim.exists(): raise RuntimeError("Envio anterior sem confirmação: "+str(claim))
    if os.getenv("GITHUB_ACTIONS")!="true": raise RuntimeError("Publicação somente no workflow")
    core.save(claim,dict(ano=year,rodada=r,tipo=kind,estado="ENVIO_INICIADO"))
    core.persist([claim])
    result=base.enviar_foto(str(path),caption,parse_mode="")
    if not result.get("ok") or not result.get("result",{}).get("message_id"): raise RuntimeError("Telegram não confirmou")
    receipt=dict(ano=year,rodada=r,tipo=kind,modelo="2026-12-04",telegram_enviado=True,message_id=result["result"]["message_id"],publicado_em=datetime.now(timezone.utc).isoformat())
    core.save(flag,receipt); claim.unlink(); core.persist([flag,path,claim])
    print("PUBLICADO",kind,receipt["message_id"])
def main():
    closed=status()
    if not closed: print("Sem encerramento anual"); return
    year,r=closed; teams=team_history(year,r); market=market_history(year,r)
    errors=[]
    def run(kind,loader,caption,annual=False):
        try: publish(kind,year,r,loader(),caption,annual)
        except Exception as e: errors.append(kind); print(kind,str(e))
    def round_teams():
        return sorted([dict(tipo=t,pontos=n(teams[(r,t)]["PONTOS_COM_CAPITAO"]),variacao=n(teams[(r,t)]["VARIACAO_TOTAL"])) for t in TYPES],key=lambda a:-a["pontos"])
    def annual_teams():
        data=[dict(tipo=t,pontos=round(sum(n(teams[(i,t)]["PONTOS_COM_CAPITAO"]) for i in range(1,r+1)),2)) for t in TYPES]
        for a in data: a["media"]=a["pontos"]/r
        return sorted(data,key=lambda a:-a["pontos"])
    def round_top():
        out={p:[] for p in POS}
        for d in read("HIST_TOP5","R",year):
            if integer(d["RODADA"])!=r: continue
            aid=integer(d["ATLETA_ID"]); pos=base.norm(d["POS"])
            if pos not in out: raise ValueError("Posição TOP5 inválida")
            out[pos].append(dict(id=aid,nome=str(d["APELIDO"])))
        scores=score_round(r,market)
        for p,items in out.items():
            if len(items)!=5 or len({a["id"] for a in items})!=5: raise ValueError("TOP5 incompleto "+p)
            for a in items: a["pontos"]=scores.get(a["id"],0.0)
        return out
    run("desempenho_times_rodada",round_teams,f"Desempenho dos times — R{r}/{year}")
    run("top5_rodada",round_top,f"TOP5 da rodada {r} — sugestões por posição")
    run("desempenho_anual",annual_teams,f"Desempenho anual dos times — {year}",True)
    try:
        ranks=annual_rank(year,r,teams,market)
        run("selecao_ano",lambda:best_selection(ranks),f"Seleção do Ano {year} — melhores atletas das sugestões",True)
        run("top5_ano",lambda:{p:ranks[p][:5] for p in POS},f"TOP5 do Ano {year} — cinco por posição",True)
    except Exception as e: errors.append("ranking_anual"); print(str(e))
    if os.getenv("PREVIEW_ONLY")!="1":
        both=all(core.confirmed(FLAGS/f"{k}_{year}_{r}.publicado.json") for k in ("desempenho_times_rodada","top5_rodada"))
        if both:
            p=FLAGS/f"desempenho_{year}_{r}.publicado.json"
            if not core.confirmed(p):
                receipt=dict(ano=year,rodada=r,times=True,top5=True,telegram_enviado=True)
                core.save(p,receipt); paths=[p]
                if year==2026:
                    cp=FLAGS/f"desempenho_rodada_{r}.publicado.json"; core.save(cp,receipt); paths.append(cp)
                core.persist(paths)
    if errors: raise RuntimeError("Pendentes: "+", ".join(errors))
if __name__=="__main__": main()
