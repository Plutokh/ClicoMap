"""Independent GRIB2 headers for the case's instantaneous regular-lat/lon fields.

This is not a GRIB value decoder. Unsupported grids/templates fail explicitly.
"""
from datetime import datetime,timedelta,timezone
from .gfs_forecast_inputs import validate_grib_message


def headers(data):
    validate_grib_message(data);sections={};offset=16
    while offset<len(data)-4:
        length=int.from_bytes(data[offset:offset+4],'big')
        if length<5 or offset+length>len(data)-4:raise ValueError('Invalid GRIB2 section boundary')
        section=data[offset+4]
        if section in (1,3,4):
            if section in sections:raise ValueError('Ambiguous multifield GRIB2 message')
            sections[section]=data[offset:offset+length]
        offset+=length
    if offset!=len(data)-4 or set(sections)!={1,3,4}:raise ValueError('Incomplete GRIB2 physical headers')
    one,grid,product=[sections[i] for i in (1,3,4)]
    uint=lambda block,a,b:int.from_bytes(block[a:b],'big')
    if len(one)!=21 or one[11]!=1 or one[19]!=0 or one[20]!=1:raise ValueError('Expected operational forecast reference time')
    issued=datetime(uint(one,12,14),one[14],one[15],one[16],one[17],one[18],tzinfo=timezone.utc)
    if len(grid)!=72 or uint(grid,12,14)!=0 or uint(grid,38,42)!=0 or grid[10]!=0:raise ValueError('Unsupported regular grid encoding')
    if len(product)!=34 or uint(product,7,9)!=0 or product[17]!=1:raise ValueError('Expected instantaneous hourly forecast template0')
    ni,nj=uint(grid,30,34),uint(grid,34,38)
    if uint(grid,6,10)!=ni*nj:raise ValueError('Grid point count differs')
    first_type=product[22]
    if first_type in (1,101):level=0
    elif first_type==103:
        scale=product[23];scale=-(scale&127) if scale&128 else scale
        level=uint(product,24,28)*10.**(-scale)
    else:raise ValueError('Unsupported forecast vertical surface')
    lead=uint(product,18,22);valid=issued+timedelta(hours=lead);scan=grid[71]
    signed=lambda value:-(value&0x7fffffff) if value&0x80000000 else value
    return dict(edition=data[7],centre=uint(one,5,7),discipline=data[6],parameterCategory=product[9],parameterNumber=product[10],
        typeOfFirstFixedSurface=first_type,level=level,dataDate=int(issued.strftime('%Y%m%d')),dataTime=issued.hour*100+issued.minute,
        indicatorOfUnitOfTimeRange=product[17],forecastTime=lead,stepType='instant',validityDate=int(valid.strftime('%Y%m%d')),validityTime=valid.hour*100+valid.minute,
        gridType='regular_ll',Ni=ni,Nj=nj,uvRelativeToGrid=int(bool(grid[54]&8)),
        iDirectionIncrementInDegrees=uint(grid,63,67)/1e6,jDirectionIncrementInDegrees=uint(grid,67,71)/1e6,
        iScansNegatively=int(bool(scan&128)),jScansPositively=int(bool(scan&64)),jPointsAreConsecutive=int(bool(scan&32)),alternativeRowScanning=int(bool(scan&16)),
        latitudeOfFirstGridPointInDegrees=signed(uint(grid,46,50))/1e6,longitudeOfFirstGridPointInDegrees=uint(grid,50,54)/1e6)
