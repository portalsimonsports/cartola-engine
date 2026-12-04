"""Arte exclusiva aprovada em 04/12/2026 — Portal SimonSports.
Sem fallback. Os campos variaveis sao os unicos pontos editados.
"""
import argparse
import hashlib
from datetime import datetime
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

BASE = Path(__file__).resolve().parents[1] / "assets" / "contagem_cartola_aprovado_2026-12-04.png"
SHA256 = "a0c7a8b7d112f3b2f2b820b119bdd97cd502806ac17eceefcacf649c0a2defff"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-BoldOblique.ttf"

def replace_field(im, rect, value, size, gold=True):
    # Remove apenas o texto antigo dentro da regiao variavel; preserva o restante.
    x0,y0,x1,y1 = rect
    roi = np.array(im.crop(rect).convert("RGB"))
    r,g,b = [roi[:,:,i].astype(np.int16) for i in range(3)]
    mask = ((r>110)&(g>85)&((r-b>25)|((r>160)&(g>160)&(b>140)))) if gold else ((r>110)&(g>110)&(b>100)&(abs(r-g)<55))
    mask = cv2.dilate(mask.astype(np.uint8)*255,np.ones((7,7),np.uint8))
    clean = cv2.inpaint(roi,mask,7,cv2.INPAINT_TELEA)
    patch = Image.fromarray(clean)
    draw = ImageDraw.Draw(patch)
    for s in range(size,19,-2):
        ft=ImageFont.truetype(FONT,s)
        bounds=draw.textbbox((0,0),value,font=ft,stroke_width=1)
        w,h=bounds[2]-bounds[0],bounds[3]-bounds[1]
        if w<=patch.width-8 and h<=patch.height-8: break
    x=(patch.width-w)//2-bounds[0]
    y=(patch.height-h)//2-bounds[1]
    draw.text((x+2,y+3),value,font=ft,fill=(12,20,12),stroke_width=2)
    if gold:
        m=Image.new("L",patch.size)
        ImageDraw.Draw(m).text((x,y),value,font=ft,fill=255,stroke_width=1,stroke_fill=255)
        gradient=np.zeros((patch.height,patch.width,3),dtype=np.uint8)
        for yy in range(patch.height):
            t=yy/max(1,patch.height-1)
            c=tuple(round(a+(z-a)*t) for a,z in zip((255,244,174),(218,147,26)))
            gradient[yy,:,:]=c
        patch.paste(Image.fromarray(gradient),(0,0),m)
    else:
        draw.text((x,y),value,font=ft,fill=(245,247,244),stroke_width=1,stroke_fill=(220,224,220))
    im.paste(patch,(x0,y0))

def render(ano,dias,data,output):
    if not BASE.is_file() or hashlib.sha256(BASE.read_bytes()).hexdigest()!=SHA256:
        raise RuntimeError("Arte aprovada ausente ou alterada; publicacao bloqueada")
    dt=datetime.strptime(data,"%d/%m/%Y")
    if dt.year!=ano or not 1<=dias<=400: raise ValueError("Ano/data/dias invalidos")
    im=Image.open(BASE).convert("RGB")
    if im.size!=(1254,1254): raise RuntimeError("Dimensao invalida")
    if ano!=2027:
        replace_field(im,(774,117,1094,233),str(ano),121)
        replace_field(im,(726,278,850,326),str(ano),46,False)
    if dias!=54:
        replace_field(im,(383,450,862,690),str(dias),288)
    if data!="27/01/2027":
        replace_field(im,(507,851,966,921),data,72)
    out=Path(output)
    out.parent.mkdir(parents=True,exist_ok=True)
    im.save(out,format="PNG",optimize=True)
    return out

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--ano",type=int,required=True)
    p.add_argument("--dias",type=int,required=True)
    p.add_argument("--data",required=True)
    p.add_argument("--saida",required=True)
    a=p.parse_args()
    print(render(a.ano,a.dias,a.data,a.saida))

if __name__=="__main__": main()
