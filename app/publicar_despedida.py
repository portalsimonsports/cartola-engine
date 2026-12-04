"""Despedida oficial, reutilizável por temporada; contagem baseada na CONFIG."""
import hashlib,json,os,re
from datetime import datetime,date,timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
import publicar_cards_oficiais_2026 as core
import publicar_encerramento_anual as annual
import publicar_mitou_rodada as base

ART=Path("assets/cards_aprovados/2026-12-04/despedida.png")
BLOB="ec830591af248d197a8f7e64c7644dc4307fbda3"
def config():
    rows=base.sheets_service().spreadsheets().values().get(spreadsheetId=base.PLANILHA_ID,range="'CONFIG'!A:B",valueRenderOption="FORMATTED_VALUE").execute().get("values",[])
    return {str(x[0]).strip():str(x[1]).strip() for x in rows if len(x)>=2}
def today(): return datetime.now(ZoneInfo("America/Sao_Paulo")).date()
def date_next(c,year):
    if c.get("PROXIMA_TEMPORADA")!=str(year): return None
    try: d=datetime.strptime(c["TEMPORADA_PROXIMA_INICIO"],"%d/%m/%Y").date()
    except (ValueError,KeyError): return None
    return d if d.year==year and d>today() else None
def art(year,dt,out):
    raw=ART.read_bytes()
    if hashlib.sha1(("blob "+str(len(raw))+"\0").encode()+raw).hexdigest()!=BLOB: raise ValueError("Arte oficial divergente")
    im=Image.open(ART).convert("RGB")
    if im.width!=im.height: raise ValueError("Arte não quadrada")
    days=(dt-today()).days if dt else None
    # Original aprovado: 2026/2027, 54 dias e previsão 27/01/2027.
    if year==2026 and dt==date(2027,1,27) and days==54:
        im.save(out); return
    im=im.resize((1248,1248),Image.Resampling.LANCZOS)
    d=ImageDraw.Draw(im)
    def field(box,text,size,fg,bg):
        d.rectangle(box,fill=bg)
        f=base.fnt(size,True)
        while d.textbbox((0,0),text,font=f)[2]>box[2]-box[0]-12 and size>15:
            size-=1; f=base.fnt(size,True)
        d.text(((box[0]+box[2])/2,(box[1]+box[3])/2),text,font=f,fill=fg,anchor="mm")
    gold=(255,211,46); ink=(10,12,12)
    if year!=2026:
        field((201,392,702,454),f"TEMPORADA {year}",54,ink,gold)
        field((273,883,988,965),f"CARTOLA {year+1}",78,gold,ink)
    if days is None:
        field((431,487,815,546),"ATÉ A PRÓXIMA",36,(255,255,255),(6,44,11))
        field((374,555,833,789),"TEMPORADA!",57,gold,ink)
        field((475,799,757,853),"EM BREVE",42,(255,255,255),(6,44,11))
        field((288,992,1060,1048),"DATA A CONFIRMAR",46,ink,gold)
    else:
        field((374,555,833,789),str(days),230,gold,ink)
        if days==1: field((475,799,757,853),"DIA",55,(255,255,255),(6,44,11))
        if dt!=date(2027,1,27): field((288,992,1060,1048),dt.strftime("%d/%m/%Y")+" — PREVISÃO DE INÍCIO",42,ink,gold)
    im.save(out)
def main():
    closed=annual.status()
    if not closed: print("Sem encerramento oficial"); return
    year,r=closed
    flag=Path(f"data/flags/despedida_{year}.publicado.json")
    if core.confirmed(flag): print("Despedida já publicada",year); return
    required=[f"desempenho_times_rodada_{year}_{r}",f"top5_rodada_{year}_{r}",f"desempenho_anual_{year}",f"selecao_ano_{year}",f"top5_ano_{year}"]
    if not all(core.confirmed(Path("data/flags")/(k+".publicado.json")) for k in required):
        print("Balanços anuais ainda não confirmados"); return
    dt=date_next(config(),year+1)
    out=Path(f"output/despedida_{year}.png");out.parent.mkdir(parents=True,exist_ok=True)
    art(year,dt,out)
    if os.getenv("PREVIEW_ONLY")=="1": return
    if os.getenv("GITHUB_ACTIONS")!="true": raise RuntimeError("Envio apenas no workflow")
    # Resolve credentials before creating the claim, never log the secrets.
    from gerar_resultados_telegram import obter_bot_token_chat_id
    obter_bot_token_chat_id()
    claim=flag.with_name(f"despedida_{year}.envio_pendente.json")
    if claim.exists(): raise RuntimeError("Conferir envio anterior")
    core.save(claim,dict(ano=year,estado="ENVIO_INICIADO"));core.persist([claim])
    caption=f"🏆 Obrigado, cartoleiros! Temporada {year} encerrada. Nos encontramos no Cartola {year+1}!"
    if dt: caption+=f"\nAté daqui {(dt-today()).days} dias! Previsão de início: {dt:%d/%m/%Y} (referência CBF, sujeita a confirmação do Cartola)."
    result=base.enviar_foto(str(out),caption,parse_mode="")
    if not result.get("ok") or not result.get("result",{}).get("message_id"): raise RuntimeError("Telegram sem confirmação")
    core.save(flag,dict(ano=year,proxima_temporada=year+1,data_inicio=str(dt) if dt else None,telegram_enviado=True,message_id=result["result"]["message_id"],publicado_em=datetime.now(timezone.utc).isoformat()))
    claim.unlink();core.persist([flag,claim,out]);print("DESPEDIDA PUBLICADA",result["result"]["message_id"])
if __name__=="__main__": main()
