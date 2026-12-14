"""Home badge is a reason to inspect, not proof of a specific harvest. No device input."""
from pathlib import Path
import re
import unicodedata
import cv2
import numpy as np


def image(path,mode):
    try:return cv2.imdecode(np.fromfile(str(path),np.uint8),mode)
    except (OSError,ValueError,cv2.error):return None


def template(app):
    root=getattr(app,'_maa_install_root',None)
    if not callable(root):return None
    path=Path(root())/'resource/template/InfrastPic/Notification/InfrastNotification.png'
    return image(path,cv2.IMREAD_COLOR)


def native_bell(app,path):
    """Official InfrastNotification ROI: (1100,0,180,300) on 1280x720."""
    t=template(app);im=image(path,cv2.IMREAD_COLOR)
    if t is None or im is None or im.shape[:2]!=(1080,1920):return None
    roi=cv2.resize(im,(1280,720))[:300,1100:1280]
    if not (0<t.shape[0]<=300 and 0<t.shape[1]<=180):return None
    s=cv2.matchTemplate(roi,t,cv2.TM_CCOEFF_NORMED);_,score,_,(x,y)=cv2.minMaxLoc(s)
    if score<.9:return None
    return dict(x=round(1.5*(1100+x+t.shape[1]/2)),y=round(1.5*(y+t.shape[0]/2)),
                score=float(score),source='MAA.InfrastNotification')


def white_shapes(im):
    mask=cv2.inRange(cv2.cvtColor(im,cv2.COLOR_BGR2HSV),(0,0,178),(180,92,255))
    return cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]


def home_badge(app,path,rows,detail=None):
    from operator_home_labels_v1 import is_home
    if not is_home(rows):return 'unknown'
    def one(word,box):
        a,b,c,d=box
        return sum(str(t).strip()==word and a<x<c and b<y<d for t,x,y in rows)==1
    if not one('基建',(1370,820,1570,992)) or not one('仓库',(1670,825,1910,1030)):return 'unknown'
    im=image(path,cv2.IMREAD_COLOR)
    if im is None or im.shape[:2]!=(1080,1920):return 'unknown'
    left,top=1565,840
    crop=im[top:938,left:1735]
    hsv=cv2.cvtColor(crop,cv2.COLOR_BGR2HSV);mask=cv2.inRange(hsv,(87,85,95),(114,255,255))
    contours=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]
    boxes=[(x,y,w,h) for x,y,w,h in map(cv2.boundingRect,contours) if 82<=w<=154 and 35<=h<=76 and 12<=x<=60]
    if not boxes:
        # Only the proved light, uncovered base tile can be empty. Never call a changed skin empty.
        slot=hsv[39:68,39:140]
        if np.mean((slot[:,:,1]<52)&(slot[:,:,2]>170))>.97 and np.count_nonzero(mask)<120:
            return 'clear'
        return 'unknown'
    if len(boxes)!=1:return 'unknown'
    t=template(app)
    if t is None:return 'unknown'
    refs=white_shapes(t)
    if not refs:return 'unknown'
    ref=max(refs,key=cv2.contourArea);x,y,w,h=boxes[0]
    bells=[q for q in white_shapes(crop[y:y+h,x:x+w]) if 4<cv2.boundingRect(q)[0]<w*.38
           and cv2.contourArea(q)>180 and cv2.matchShapes(ref,q,cv2.CONTOURS_MATCH_I1,0)<.17]
    if len(bells)!=1:return 'unknown'
    x+=left;y+=top
    def digits(tokens):
        return {int(s) for t,a,b in tokens if x+w*.44<a<x+w and y<b<y+h
                and re.fullmatch(r'\d{1,2}',s:=unicodedata.normalize('NFKC',str(t)).strip())}
    values=digits(rows)
    if not values:
        recognize=getattr(getattr(app,'_ocr_engine',None),'text_recognizer',None)
        shapes=[q for q in white_shapes(im[y:y+h,x:x+w]) if .43*w<cv2.boundingRect(q)[0]<.96*w
                and .30*h<=cv2.boundingRect(q)[3]<.82*h and cv2.boundingRect(q)[2]<w*.30]
        if callable(recognize) and 1<=len(shapes)<=2:
            a,b,c,d=cv2.boundingRect(np.concatenate(shapes))
            ink=cv2.inRange(cv2.cvtColor(im[y:y+h,x:x+w],cv2.COLOR_BGR2HSV),(0,0,178),(180,92,255))[b:b+d,a:a+c]
            glyph=cv2.copyMakeBorder(255-ink,4,4,4,4,cv2.BORDER_CONSTANT,value=255)
            rec,_=recognize([cv2.cvtColor(cv2.resize(glyph,None,fx=3,fy=3),cv2.COLOR_GRAY2BGR)])
            values={int(v) for s,score in rec if score>=.85 and re.fullmatch(r'\d{1,2}',v:=unicodedata.normalize('NFKC',str(s)).strip())}
    if len(values)==1 and next(iter(values))>0:
        if detail is not None:detail['count']=next(iter(values))
        return 'pending'
    return 'unknown'


def observe_home(app, first=None):
    if not callable(getattr(app,'goto_main_menu',None)) or app._maa_task_queue_running() is not False or (first is None and not app.goto_main_menu()):
        return dict(status='unknown',evidence=[])
    proof=[]
    for i in range(2):
        if i==0 and first is not None:path,rows=first;path=str(path)
        else:path=str(app.shot('base_closeout_badge_'+str(i)));rows=app.ocr(path)
        details={};score=home_badge(app,path,rows,details)
        if score=='pending':
            details['entry']=next(([int(x),int(y)] for s,x,y in rows if str(s).strip()=='基建' and 1370<x<1570 and 820<y<992),None)
        proof.append(path)
        if score!='clear':return dict(status=score,evidence=proof,**details)
        if i==0:app.wait(.35)
    return dict(status='clear' if proof[0]!=proof[1] else 'unknown',evidence=proof)
