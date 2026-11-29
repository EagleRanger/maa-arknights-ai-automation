"""Shared read-only card geometry from the established mastery roster audit."""

def roster(row):
    top={t for t,x,y in row['items'] if y<100}
    return '等级' in top and bool({'稀有度','信赖值'} & top)


def cards(row):
    result={};duplicates=set()
    for text,x,y in row['items']:
        if 35<=x<=1880 and (525<=y<=563 or 1005<=y<=1043):
            name=str(text).strip()
            if name in result:duplicates.add(name)
            result[name]=(int(x),int(y))
    return {name:point for name,point in result.items() if name and name not in duplicates}


def card_body(point,retry=False):
    return max(45,point[0]-(60 if retry else 50)),point[1]-(150 if retry else 100)
