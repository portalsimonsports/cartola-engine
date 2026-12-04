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
    pos=POS.get(int(float(p)),str(p)) if re.fullmatch(r"\d+(?:\.0+)?",str(p)) else base.norm(p)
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
    if abs(sum(p["pontos"]*(1.5 if p["cap"] else 1) for p in ps)-total)>0.15: raise ValueError("Pontuação oficial exige escalação efetiva/substituições")
    # Custo anterior e valorização calculados pelos 12 atletas efetivos.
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
    src=load_art(kind)
    im=src.resize((1016,1930),Image.Resampling.LANCZOS)
    d=ImageDraw.Draw(im)
    def rect(box,fill): d.rectangle(tuple(round(v*2) for v in box),fill=fill)
    def txt(box,value,size,fg=(250,250,250),bg=None):
        if bg is not None: rect(box,bg)
        x1,y1,x2,y2=[v*2 for v in box]
        value=str(value); f=base.fnt(size*2,True)
        while (d.textbbox((0,0),value,font=f)[2]>x2-x1-8 or d.textbbox((0,0),value,font=f)[3]>y2-y1) and size>6:
            size-=1; f=base.fnt(size*2,True)
        d.text(((x1+x2)/2,(y1+y2)/2),value,font=f,fill=fg,anchor="mm")
    gold=(255,222,46); ink=(6,9,12); blue=(4,18,39)
    if kind=="selecao_da_rodada":
        txt((122,175,386,218),f"RODADA {r}",30,ink,(245,168,20))
        vals=[(40,263,233,298),(261,261,469,298),(37,339,240,376),(267,339,470,376)]
        top=388; jersey=(85,405,165,458)
    elif kind=="mitamos":
        txt((103,156,409,191),team["nome"],23,ink,(255,209,37))
        txt((159,202,354,230),f"RODADA {r}",25,blue,(231,246,255))
        vals=[(40,266,239,300),(267,266,476,301),(34,342,242,377),(267,342,478,377)]
        top=388; jersey=(84,404,166,457)
    else:
        txt((145,205,351,233),f"RODADA {r}",24,ink,(245,245,245))
        vals=[(42,294,233,325),(261,294,468,325),(42,363,235,396),(262,363,469,396)]
        top=409; jersey=(139,412,218,458)
    txt(vals[0],team["esquema"],29,gold,ink)
    txt(vals[1],money(team["total"])+" pts",27,bg=ink)
    txt(vals[2],"C$ "+money(team["custo"]),25,bg=ink)
    v=team["variacao"]
    txt(vals[3],"C$ "+("+" if v>=0 else "")+money(v),25,(64,240,56) if v>=0 else (255,90,90),ink)
    # Preserve the approved frame/header/footer and reuse an actual shirt from
    # that exact template. Replace the example lineup within the pitch only.
    # The field is dynamic so every legal formation and the coach fit.
    import numpy as np
    from PIL import ImageFilter
    shirt=src.crop(jersey).convert("RGBA")
    arr=np.array(shirt); rgb=arr[:,:,:3].astype(int)
    # Remove green pitch surrounding the white shirt; retain its fabric/shadow.
    green=(rgb[:,:,1]>rgb[:,:,0]+13)&(rgb[:,:,1]>rgb[:,:,2]+10)
    arr[:,:,3]=np.where(green,0,255)
    shirt=Image.fromarray(arr,"RGBA")
    # Replace the interior in its original perspective, including every old
    # example name, score and captain badge, without touching the decorative border.
    bottom=806
    def polygon(points,fill,outline=None,width=1):
        pts=[(round(x*2),round(y*2)) for x,y in points]
        d.polygon(pts,fill=fill)
        if outline: d.line(pts+[pts[0]],fill=outline,width=width)
    corners=[(51,top),(459,top),(499,bottom-19),(380,bottom-3),(254,bottom+1),(128,bottom-3),(8,bottom-19)]
    polygon(corners,(16,99,25))
    # alternating grass stripes following the same tapered field
    for j in range(10):
        if j%2==0:
            y1=top+3+j*(bottom-top-24)/10; y2=top+3+(j+1)*(bottom-top-24)/10
            def side(y): return 52-43*(y-top)/(bottom-top-19)
            polygon([(side(y1),y1),(508-side(y1),y1),(508-side(y2),y2),(side(y2),y2)],(28,119,34))
    line=(224,239,222)
    d.line([(round(x*2),round(y*2)) for x,y in [(56,top+5),(451,top+5),(490,bottom-22),(18,bottom-22),(56,top+5)]],fill=line,width=4)
    mid=(top+bottom-18)/2
    d.line((50,mid*2,966,mid*2),fill=line,width=3)
    d.ellipse((425,mid*2-62,591,mid*2+62),outline=line,width=3)
    d.rectangle((390,(top+5)*2,626,(top+39)*2),outline=line,width=3)
    d.rectangle((270,(bottom-63)*2,746,(bottom-22)*2),outline=line,width=3)
    def athlete(p,x,y,width):
        sw=min(65,width-5); sh=round(sw*shirt.height/shirt.width)
        icon=shirt.resize((round(sw*2),round(sh*2)),Image.Resampling.LANCZOS)
        im.paste(icon,(round((x-sw/2)*2),round((y-sh/2)*2)),icon)
        box=(x-width/2,y+sh/2-2,x+width/2,y+sh/2+39)
        d.rounded_rectangle(tuple(round(v*2) for v in box),radius=12,fill=ink)
        txt((box[0]+2,box[1],box[2]-2,box[1]+20),p["nome"].upper()+(" (C)" if p["cap"] else ""),14)
        txt((box[0]+2,box[1]+19,box[2]-2,box[3]),money(p["pontos"]),17,gold)
    groups=[[p for p in team["players"] if p["pos"] in positions] for positions in [("ATA",),("MEI",),("LAT","ZAG"),("GOL","TEC")]]
    for j,group in enumerate(groups):
        w=min(125,464/len(group)-6)
        for i,p in enumerate(group):
            pp=dict(p)
            if p["pos"]=="TEC": pp["nome"]="TEC. "+p["nome"]
            athlete(pp,22+(i+.5)*464/len(group),top+29+j*(bottom-top-98)/3,w)
    target.parent.mkdir(parents=True,exist_ok=True)
    im.save(target)
    return target
def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
def confirmed(path):
    if not path.exists(): return False
    try:
        d=json.loads(path.read_text(encoding="utf-8"))
        return d.get("telegram_enviado") is True or d.get("status")=="PUBLICADO_COM_SUCESSO"
    except (ValueError,OSError): return False
def publish(kind,year,r,team,sub=""):
    suffix=f"{year}_{r}"+("_"+sub.lower() if sub else "")
    flag=FLAGS/f"{kind}_{suffix}.publicado.json"
    compat={"selecao_da_rodada":f"selecao_fantastica_rodada_{r}.publicado.json","mito_da_rodada_do_cartola":f"mito_cartola_rodada_{r}.publicado.json","mitamos":f"mitou_rodada_{r}_{sub.lower()}.publicado.json"}[kind]
    if confirmed(flag) or (year==2026 and confirmed(FLAGS/compat)): 
        print(kind,year,r,sub,"já publicado"); return
    if kind=="mitamos" and year==2026:
        old=FLAGS/f"mitou_rodada_{r}.publicado.json"
        if confirmed(old) and base.norm(json.loads(old.read_text()).get("tipo")).replace("TIME_","")==sub:
            print(kind,year,r,sub,"já publicado no legado"); return
    out=OUT/f"{kind}_{suffix}.png"
    render(kind,year,r,team,out)
    if os.getenv("PREVIEW_ONLY")=="1":
        print("PREVIEW",out); return
    claim=FLAGS/f"{kind}_{suffix}.envio_pendente.json"
    if claim.exists(): raise RuntimeError("Envio anterior sem recibo; conferir Telegram antes de repetir: "+str(claim))
    if os.getenv("GITHUB_ACTIONS")!="true": raise RuntimeError("Envio somente pelo workflow autorizado")
    save(claim,dict(ano=year,rodada=r,tipo=kind,modelo="2026-11-30",estado="ENVIO_INICIADO",criado_em=datetime.now(timezone.utc).isoformat()))
    persist([claim])
    caption=f"{kind.replace('_',' ').upper()} | {year} — R{r}"
    if team.get("nome"): caption+="\n"+team["nome"]
    caption+=f"\n{money(team['total'])} pontos | Custo C$ {money(team['custo'])} | Variação C$ {money(team['variacao'])}"
    result=base.enviar_foto(str(out),caption,parse_mode="")
    if not result.get("ok") or not result.get("result",{}).get("message_id"): raise RuntimeError("Telegram sem confirmação")
    receipt=dict(ano=year,rodada=r,tipo=kind,modelo="2026-11-30",telegram_enviado=True,message_id=result["result"]["message_id"],publicado_em=datetime.now(timezone.utc).isoformat(),pontos=team["total"],custo=team["custo"],variacao=team["variacao"])
    save(flag,receipt)
    claim.unlink()
    paths=[flag,out,claim]
    if year==2026:
        cp=FLAGS/compat; save(cp,receipt); paths.append(cp)
    persist(paths)
    print("PUBLICADO",kind,year,r,sub,receipt["message_id"])
def persist(paths):
    if os.getenv("GITHUB_ACTIONS")!="true": return
    import time
    subprocess.run(["git","add","-A","--",*map(str,paths)],check=True)
    subprocess.run(["git","commit","-m","Cartola: registra estado individual do card oficial"],check=True)
    for attempt in range(5):
        subprocess.run(["git","fetch","origin","main"],check=True)
        rebased=subprocess.run(["git","rebase","origin/main"]).returncode==0
        if rebased and subprocess.run(["git","push","origin","HEAD:main"]).returncode==0: return
        if not rebased: subprocess.run(["git","rebase","--abort"],check=False)
        time.sleep(3*(attempt+1))
    raise RuntimeError("Não foi possível persistir o estado no GitHub")
def main():
    status=requests.get("https://api.cartola.globo.com/mercado/status",timeout=45)
    status.raise_for_status(); d=status.json()
    year=integer(d["temporada"]); r=integer(d["rodada_atual"]); s=integer(d["status_mercado"])
    if s==6 and r==integer(d["rodada_final"]) and d.get("game_over") is True and d.get("bola_rolando") is False: pass
    elif s==1 and r>1: r-=1
    else: print("Sem rodada elegível"); return
    manual=int(os.getenv("RODADA_MANUAL") or "0")
    if manual:
        if not 1<=manual<=r: raise ValueError("Rodada manual não encerrada")
        r=manual
    market={integer(x["ATLETA_ID"]):x for x in rows("HIST_ATLETAS_API",year,r,"N")}
    failures=[]
    for kind,loader in [("selecao_da_rodada",lambda:selection(year,r,market)),("mito_da_rodada_do_cartola",lambda:mito(year,r,market))]:
        try: publish(kind,year,r,loader())
        except Exception as e: failures.append(kind); print(kind, str(e))
    try:
        eligible=mitamos(year,r)
        for t,team in eligible: publish("mitamos",year,r,team,t)
        if os.getenv("PREVIEW_ONLY")!="1":
            p=FLAGS/f"mitamos_{year}_{r}.processado.json"
            if not p.exists():
                record=dict(ano=year,rodada=r,status="ELEGIVEIS_PROCESSADOS" if eligible else "SEM_TIMES_ELEGIVEIS",quantidade_mitou=len(eligible))
                save(p,record); paths=[p]
                if year==2026:
                    cp=FLAGS/f"mitou_rodada_{r}.processado.json"; save(cp,record); paths.append(cp)
                persist(paths)
    except Exception as e: failures.append("mitamos"); print("mitamos",str(e))
    if failures: raise RuntimeError("Pendentes: "+", ".join(failures))
if __name__=="__main__": main()
