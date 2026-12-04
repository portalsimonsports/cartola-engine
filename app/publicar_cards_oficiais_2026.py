"""Publicações oficiais individuais. Sem fallback visual; dados sempre por ANO+RODADA."""
from __future__ import annotations
import hashlib, json, math, os, re, subprocess
from datetime import datetime, timezone
from pathlib import Path
from collections import Counter
from PIL import Image, ImageDraw, ImageFont
import requests
import publicar_mitou_rodada as base

ROOT=Path("assets/cards_aprovados/2026-11-30")
FLAGS=Path("data/flags")
OUT=Path("output")
POS={1:"GOL",2:"LAT",3:"ZAG",4:"MEI",5:"ATA",6:"TEC"}
TYPES={"ECONOMICO":"TIME ECONÔMICO","INTERMEDIARIO":"TIME INTERMEDIÁRIO","PONTUACAO":"TIME PONTUAÇÃO"}
SCHEMES={1:"3-4-3",2:"3-5-2",3:"4-3-3",4:"4-4-2",5:"4-5-1",6:"5-3-2",7:"5-4-1"}
def n(v):
    if v is None or str(v).strip()=="": raise ValueError("Dado numérico ausente")
    s=str(v).strip().replace("C$","").replace(" ","")
    if "," in s: s=s.replace(".","").replace(",",".")
    x=float(s)
    if not math.isfinite(x): raise ValueError("Número inválido")
    return x
def integer(v): return int(n(v))
def yes(v): return str(v).strip().upper() in ("SIM","TRUE","1")
def rows(tab,year,round_,last="Z"):
    svc=base.sheets_service()
    matrix=svc.spreadsheets().values().get(spreadsheetId=base.PLANILHA_ID,range=f"'{tab}'!A:{last}",valueRenderOption="UNFORMATTED_VALUE").execute().get("values",[])
    if not matrix: raise ValueError("Aba vazia: "+tab)
    headers=[base.norm(k) for k in matrix[0]]
    if "ANO" not in headers or "RODADA" not in headers: raise ValueError("ANO/RODADA ausentes: "+tab)
    ans=[]
    for row in matrix[1:]:
        d=dict(zip(headers,row))
        try:
            if integer(d.get("ANO"))==year and integer(d.get("RODADA"))==round_: ans.append(d)
        except (ValueError,TypeError): continue
    return ans
def player(row,idkey,ptskey,poskey):
    p=row[poskey]
    pos=POS.get(int(p),str(p)) if str(p).isdigit() else base.norm(p)
    name=str(row.get("APELIDO") or "").strip()
    if not name or pos not in POS.values(): raise ValueError("Atleta inválido")
    return dict(id=integer(row[idkey]),nome=name,pos=pos,pontos=n(row[ptskey]),cap=yes(row.get("IS_CAPITAO",row.get("CAPITAO"))))
def unique_players(items):
    result={}
    for p in items: result[p["id"]]=p
    return list(result.values())
def validate(team):
    ps=team["players"]
    counts=Counter(p["pos"] for p in ps)
    scheme=team["esquema"]
    if not re.fullmatch(r"[345]-[345]-[123]",scheme): raise ValueError("Esquema inválido")
    a,b,c=map(int,scheme.split("-"))
    if len(ps)!=12 or counts["GOL"]!=1 or counts["TEC"]!=1 or counts["LAT"]+counts["ZAG"]!=a or counts["MEI"]!=b or counts["ATA"]!=c or sum(p["cap"] for p in ps)!=1: raise ValueError("Escalação incompleta ou inconsistente")
    for k in ("total","custo","variacao"): n(team[k])
    if team["custo"]<=0: raise ValueError("Custo inválido")
    return team
def selection(year,r,market):
    h=rows("Seleção da Rodada Resumo",year,r)[-1]
    ps=unique_players([player(x,"ATLETA_ID","PONTOS","POSICAO") for x in rows("Seleção da Rodada",year,r) if 1<=integer(x["ORDEM"])<=12])
    total=n(h["TOTAL_COM_CAPITAO"])
    if abs(sum(p["pontos"]*(1.5 if p["cap"] else 1) for p in ps)-total)>0.15: raise ValueError("Total da seleção diverge dos atletas")
    cost,variation=finance(ps,market)
    return validate(dict(total=total,esquema=str(h["ESQUEMA_VENCEDOR"]),custo=cost,variacao=variation,players=ps))
def finance(ps,market):
    vals=[market[p["id"]] for p in ps]
    # Preço de fechamento menos variação da rodada = custo anterior à rodada.
    return round(sum(n(x["PRECO"])-n(x["VARIACAO"]) for x in vals),2),round(sum(n(x["VARIACAO"]) for x in vals),2)
def mito(year,r,market):
    h=rows("HIST_DESTAQUES_POS_RODADA",year,r,"AT")
    if len(h)!=1: raise ValueError("Destaque oficial ausente ou duplicado")
    d=h[0]; tid=integer(d["MITO_TIME_ID"])
    roster=[x for x in rows("HIST_ESCALACOES_MITO",year,r,"W") if integer(x["MITO_TIME_ID"])==tid and not yes(x.get("RESERVA"))]
    ps=unique_players([player(x,"ATLETA_ID","PONTOS_ATLETA","POSICAO_ID") for x in roster])
    total=n(d["MITO_PONTOS"])
    if not roster or any(abs(n(x["MITO_PONTOS"])-total)>0.1 for x in roster): raise ValueError("Mito divergente do destaque oficial")
    # Valor do time informado pela API; variação calculada pelos titulares.
    cost,var=finance(ps,market)
    return validate(dict(total=total,esquema=SCHEMES[integer(roster[0]["ESQUEMA_ID"])],custo=cost,variacao=var,players=ps,nome=str(d["MITO_NOME_TIME"])))
def mitamos(year,r):
    teams={}
    for x in rows("HIST_TIMES",year,r):
        t=base.norm(x.get("TIPO_TIME")).replace("TIME_","")
        if t in TYPES: teams[t]=x
    if set(teams)!=set(TYPES): raise ValueError("Histórico dos três times incompleto")
    results=[]
    if all(n(x["PONTOS_COM_CAPITAO"])<100 for x in teams.values()): return results
    athletes=rows("HIST_JOGADORES",year,r)
    for t,x in teams.items():
        total=n(x["PONTOS_COM_CAPITAO"])
        if total<100: continue
        ps=unique_players([player(z,"ATLETA_ID","PONTOS","POS") for z in athletes if base.norm(z.get("ORIGEM")).replace("TIME_","")==t and base.norm(z.get("STATUS"))!="RESERVA"])
        cap=base.limpar_capitao(x["CAPITAO_SUGERIDO"])
        for p in ps: p["cap"]=base.norm(p["nome"])==base.norm(cap)
        results.append((t,validate(dict(total=total,esquema=str(x["OBS"]),custo=n(x["CUSTO_TOTAL"]),variacao=n(x["VARIACAO_TOTAL"]),players=ps,nome=TYPES[t]))))
    return results
def load_art(kind):
    manifest=json.loads((ROOT/"manifest.json").read_text())
    item=next(x for x in manifest["cards"] if x["id"]==kind)
    path=Path(item["path"]); data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=item["sha256"]: raise ValueError("Arte oficial alterada")
    im=Image.open(path).convert("RGB")
    if im.size!=(item["width"],item["height"]): raise ValueError("Dimensões divergentes")
    return im
def money(v): return f"{v:.2f}".replace(".",",")
def render(kind,year,r,team,target):
    validate(team)
    im=load_art(kind)
    # Coordenadas em escala da referência original 508x965; preservar moldura,
    # cabeçalho, campo, troféus e rodapé. Substituir toda área de dados.
    im=im.resize((1016,1930),Image.Resampling.LANCZOS)
    d=ImageDraw.Draw(im)
    def rect(box,fill): d.rectangle(tuple(int(v*2) for v in box),fill=fill)
    def txt(box,value,size,fg=(250,250,250),bg=None):
        if bg is not None: rect(box,bg)
        x1,y1,x2,y2=[v*2 for v in box]
        value=str(value)
        f=base.fnt(size*2,True)
        while (d.textbbox((0,0),value,font=f)[2]>x2-x1-6 or d.textbbox((0,0),value,font=f)[3]>y2-y1) and size>7:
            size-=1; f=base.fnt(size*2,True)
        d.text(((x1+x2)/2,(y1+y2)/2),value,font=f,fill=fg,anchor="mm")
    gold=(255,217,52); ink=(8,12,14); blue=(4,22,45)
    # boxes are relative to original card crop (global y minus 57).
    if kind=="selecao_da_rodada":
        txt((110,178,393,221),f"RODADA {r}",30,ink,(245,164,22)); offset=0
    elif kind=="mitamos":
        txt((103,158,416,195),team["nome"],23,ink,(255,208,33))
        txt((153,200,365,230),f"RODADA {r}",24,blue,(231,246,255)); offset=3
    else:
        txt((142,205,365,233),f"RODADA {r}",23,ink,(245,245,245)); offset=31
    # Four metric value fields, retaining their labels and frames.
    y=offset
    txt((34,263+y,236,297+y),team["esquema"],29,gold,ink)
    txt((260,263+y,469,297+y),money(team["total"])+" pts",27,bg=ink)
    txt((31,341+y,236,375+y),"C$ "+money(team["custo"]),25,bg=ink)
    v=team["variacao"]
    txt((259,341+y,470,375+y),"C$ "+("+" if v>=0 else "")+money(v),25,(64,240,56) if v>=0 else (255,90,90),ink)
    # The sample field contains names, shirts and scores; replace the entire
    # interior using the approved pitch's color palette, preserving its border.
    top=394 if kind!="mito_da_rodada_do_cartola" else 410
    bottom=796
    rect((22,top+4,486,bottom-2),(15,100,27))
    for j in range(8):
        if j%2==0: rect((23,top+5+j*(bottom-top)/8,485,top+5+(j+1)*(bottom-top)/8),(25,122,37))
    d.rectangle((48,(top+10)*2,968,(bottom-8)*2),outline=(232,245,228),width=3)
    mid=(top+bottom)/2
    d.line((48,mid*2,968,mid*2),fill=(232,245,228),width=3)
    d.ellipse((440,mid*2-68,576,mid*2+68),outline=(232,245,228),width=3)
    def athlete(p,x,y,width):
        # compact white jersey and two-line name/score panel
        cx=x*2; cy=y*2; w=width*2
        d.polygon([(cx-21,cy-31),(cx-38,cy-21),(cx-33,cy-5),(cx-22,cy-10),(cx-22,cy+13),(cx+22,cy+13),(cx+22,cy-10),(cx+33,cy-5),(cx+38,cy-21),(cx+21,cy-31),(cx+9,cy-25),(cx-9,cy-25)],fill=(245,245,245),outline=(170,170,170))
        box=(x-width/2,y+9,x+width/2,y+49)
        d.rounded_rectangle(tuple(int(v*2) for v in box),radius=12,fill=ink)
        txt((box[0]+1,y+9,box[2]-1,y+28),p["nome"].upper()+(" (C)" if p["cap"] else ""),15)
        txt((box[0]+1,y+28,box[2]-1,y+48),money(p["pontos"]),17,gold)
    groups=[[p for p in team["players"] if p["pos"] in positions] for positions in [("ATA",),("MEI",),("LAT","ZAG"),("GOL","TEC")]]
    for j,group in enumerate(groups):
        w=min(123,445/len(group)-5)
        for i,p in enumerate(group): athlete(p,29+(i+.5)*450/len(group),top+30+j*(bottom-top-65)/3,w)
    target.parent.mkdir(parents=True,exist_ok=True)
    im.save(target)
    return target
def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
def publish(kind,year,r,team,sub=""):
    suffix=f"{year}_{r}"+("_"+sub.lower() if sub else "")
    flag=FLAGS/f"{kind}_{suffix}.publicado.json"
    legacy={"selecao_da_rodada":f"selecao_fantastica_rodada_{r}.publicado.json","mitamos":f"mitou_rodada_{r}_{sub.lower()}.publicado.json"}.get(kind)
    if flag.exists() or (year==2026 and legacy and (FLAGS/legacy).exists()): return
    out=OUT/f"{kind}_{suffix}.png"
    render(kind,year,r,team,out)
    if os.getenv("PREVIEW_ONLY")=="1": return
    result=base.enviar_foto(str(out),f"{kind.replace('_',' ').upper()} | {year} — R{r}",parse_mode="")
    if not result.get("ok") or not result.get("result",{}).get("message_id"): raise RuntimeError("Telegram sem confirmação")
    save(flag,dict(ano=year,rodada=r,tipo=kind,modelo="2026-11-30",telegram_enviado=True,message_id=result["result"]["message_id"],publicado_em=datetime.now(timezone.utc).isoformat()))
    persist([flag,out])
def persist(paths):
    if os.getenv("GITHUB_ACTIONS")!="true": return
    subprocess.run(["git","add","--",*map(str,paths)],check=True)
    subprocess.run(["git","commit","-m","Cartola: registra card oficial confirmado"],check=True)
    subprocess.run(["git","pull","--rebase","origin","main"],check=True)
    subprocess.run(["git","push","origin","HEAD:main"],check=True)
def main():
    status=requests.get("https://api.cartola.globo.com/mercado/status",timeout=45)
    status.raise_for_status(); d=status.json()
    year=integer(d["temporada"]); r=integer(d["rodada_atual"]); s=integer(d["status_mercado"])
    if s==6 and r==integer(d["rodada_final"]) and d.get("game_over") is True and d.get("bola_rolando") is False: pass
    elif s==1 and r>1: r-=1
    else: print("Sem rodada elegível"); return
    market={integer(x["ATLETA_ID"]):x for x in rows("HIST_ATLETAS_API",year,r,"N")}
    failures=[]
    for kind,loader in [("selecao_da_rodada",lambda:selection(year,r,market)),("mito_da_rodada_do_cartola",lambda:mito(year,r,market))]:
        try: publish(kind,year,r,loader())
        except Exception as e: failures.append(kind); print(kind, str(e))
    try:
        eligible=mitamos(year,r)
        for t,team in eligible: publish("mitamos",year,r,team,t)
        if not eligible and os.getenv("PREVIEW_ONLY")!="1":
            p=FLAGS/f"mitamos_{year}_{r}.processado.json"
            if not p.exists():
                save(p,dict(ano=year,rodada=r,status="SEM_TIMES_ELEGIVEIS")); persist([p])
    except Exception as e: failures.append("mitamos"); print("mitamos",str(e))
    if failures: raise RuntimeError("Pendentes: "+", ".join(failures))
if __name__=="__main__": main()
