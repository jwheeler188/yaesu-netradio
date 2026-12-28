"""VARA's text compression, unpacking only: for the VARA page's monitor (ft897_vmon.py). xara-monitor unpacks the text itself when it
heard the connection from its start; joined later it can't know the kind of compression and hands the bytes over as they are.

The method and its table are from xara by x0rro (crates/xara-arq/src/textcomp.rs and textcomp.dict in third_party/xara), here in Python.
MIT License, Copyright (c) 2026 x0rro; the full text is in third_party/xara/LICENSE."""
import base64, zlib

_T = None; MAX_CODE = 10


def _tables():
    """8 states, each {code bits as text: (phrase, next state or 0)}; an escape has no phrase."""
    global _T
    if _T is None:
        T = []
        for ln in zlib.decompress(base64.b85decode("".join(DICT.split()))).decode().splitlines():
            f = ln.split(" ")
            if f[0] == "S": T.append(({}, f[3:5] if f[3] != "-" else None))
            else: T[-1][0].setdefault(f[2], (b"" if f[1] == "-" else bytes.fromhex(f[1]), int(f[3])))
        for codes, esc in T:
            if esc: codes.setdefault(esc[0], (b"", int(esc[1])))
        _T = [c for c, _ in T]
    return _T


def unpack(data):
    """The text of one frame, None = not this compression. Every frame stands alone: 3 bits say the state it starts in."""
    b = "".join(f"{x:08b}" for x in data)
    if not b: return None
    b = b.rstrip(b[-1])                      # (filled up with the opposite of the last bit)
    if len(b) < 3: return None
    T = _tables(); st = int(b[:3], 2); i = 3; out = bytearray()
    while i < len(b):
        for n in range(1, min(MAX_CODE, len(b) - i) + 1):
            h = T[st].get(b[i:i + n])
            if h: break
        else: return None
        out += h[0]; i += n
        if h[1]: st = h[1] - 1
    return bytes(out)


DICT = """
c-
nPY*_GfZ4E*0HNMPRsA;1n`Bj^ZhW9J{j+Ng@7XZQ6?&lH6?bs+i21?RnY!M{K6A18nP<Kmf$UQzUvnk0v;dC!kLy63xSPDS$l{?_zp`?r+*yltniHja1x9VMMfw5BLtQ`w4td!!Oel<K}N>Fa_HNn
di$H9zlENnZKhqYv^fB;_lIvdcG3@1fE7lHU=+E8DiQy-Yb%)U3PsSZ&PU)W+=FdwX-7tZk|K^$l(K+|J_La6H-ozK#1Hk58dBeTU`>+r-
*l;ohc|{krhC!+3aX;+40<Qu#&|9O2viElQ5|<I&fKcvqTzTe-<<jyKjE+M02QxKqyi?I766_@fQ@-P4bg?_}Ce&^>-
b<nKz~iw*D1yu)REPgq|i_<nES@ZWXjnD^q}b5EaQj62XxbL#=sX{T)K`xY$zz3NYwQq!i0!Rp)nZEb(c+g9Ge-^tp#eLH}*cw53N@syOy$8$-)^%KhQZOUU}jjxW~ADv@a_GNlxDhyi)-^G-
scAr>n+g=XAjxhud|KAFY_5azct28I=2PCh#buBeL3-b`~^x-
==4o$gtL*X4hV8HLpjEJ|dJjc)8zsB4SsJB^1$HDUMJmrhHK6wtVX><F3a(#}H+!!avHW@~`On<Fggf%qgZVNC_wCOaMrZgNNx1mY3#Zc<o*0?UY8bVJstLN$5b^sW&xM|;+c4ugFVa!lWjVPyfX4n
l@#*3+d=zBszFi?Si1l)1@FykF8{ihIv7hWn{#^Dy_)`uAV$z!}IR3qbK0w$k{Azzv+>qn$Y40-aD--sb!4RgDC5ra>_+^;9b_|cilLq6@q*uMf(z7T^ChB<#!V(=Kh@1Om<TXnPz>z|0Rz8#p#cDu
#PX>{<Y;7?-k0hsa|F~;xS3+v6m-0wz={ztcO==;&#A9`H$SN%-tXn|1dE!1fpEeuxOz3^<V(Skn1k+RP-
S}<4Wevj@)Mhn(_j?jdbySMP>p3#Dlx9&1I@;+M7=NWDlEoHbv81T_sXv1N&zy)kQywR|a(GpsWZQjuRZ4S$upXADXAhz+m0AofUiNUJ_4L%Wr&%l%~#NanLQ_Ane;16KRpTyuVy1dB&PcGQs^nu_X
Vv`ST|KnytAO<hMkPnd<ygDood?E&)fhk{z!MFVny$m}s_yd^oCo%ZTEjARYTP!HtZn2;6xW#(#ylwjzvjR_@6SDzNjT5s-
Pkj@!M^9~QI1yv~3{3ki#E{<{jt}xXG57<R^Pj{R|8kx$OJU5LvWG9sdRV8JodF}e@Ce_KkAWCG!#m_-BnGbt_>@n?;4?7g3o-
Z&PXx;E#NZEL%AdsG@x<u!S7PutFy$X&<F!57#{Fv`1~0&n*GLRroo8GXi=&=#RV;3K##OO6?ip9b;*4ip6?=Dh##OO*gJ)b7i(8&?RV<Es##OO6?-^Ic;-F_-
6?>O>##OO6&p2f`jQ73RyQjaG#o}~-
<ch_8&u5faTm}Z8fhk{z!EeqpE{VM>Jfo7>yUH^zi$y!nxGWayJY$wvr1Oke4d1|_$34$D{qeayv8ShJAO<hMn7=)xC;QLpU>@KTG58Ej`9chSa}3pnch_?Tv6u&Q0)G;NzZ}E3;p%$EB=)9f2siw=
p4^B%r+t|0zXW3N0u1>QiNULbd4f;G;Ird{!Ehl4-}XQ5zwE@|4`9ll#EAEogLxy`S7PutFkcK0vGE(SM&ADxh`|dm<hMu+p6@ZrCt~n<%}Te@-
*1LDluszX6N5j1DSr}!zgUd`&q@a6Z&o(IKg7oGD6eq-JrIKzV94*07`(bL$NxPMgU`T}FT~(C7v}iC@5JB_V9KAw;4c^E_`g?T@Ha5!A7bMVl!G|`5!~|TJj5+8&Lg_zy?LlxUYkd9VUGVt2Bv%=2
EQ>21<$;b^2eHo9_N~e9@nTWHC#vau;H5}EbtGp@ux>}4f!(=gGUa)`OioUUVE-
#IIVf{nR}jLxb&RD@V4g7=f396=dZl^92tn=tLF`d>zY@e_nKFq&ze_Xe$A_|u;$g5ta<en*Sz}DHLt$Xnpa<W&8x4n=GE7>=GE7)y!txUy!txVy!yJ<y!xtZUVYtbUVS}lUS0i~SJ$xS)m7HKy2dr
Hu8MLD<r6V@<n5fl7Gm(*nwQso&CBbt=H>NV^YVJRC1<U5&C~0>=IQlW^Yq(_ZhilEAO<hMkiR1_cq>5l{ojcgd<Ld`AqL;`Rq%VyRt+<IrTj?@{&Kxk+;DYEetzF>$<FV`ExGyQ-IAF<!7X|DBW@{
nKG7{%`hzkd=YJA0_zX<>LJWR$Ax!rF?8M*?V9KAw;4c^E`2SR5@Ha5!A7ZNos8v|U`!glgSgNnyULID+^!nsme3a-%jkV=YtTgt5h&`BD#OfQ57RZ@&j-
rnx409E4DdDl6l&9Kkgp!QPT%SeV*jo$5bk|m`uPRZ#qP*_9>7i9LRjV0bBi7*;Jt@$yA?6-EC*>f6?t2<vYnn>^`dZ`17aWxHZP~XA^NF%DGLDMXQ`SJ}QUeZk@~E-
DSo&E`{uKAyPg>mUP5EJGB*U{WjVx3zC0v{6$2H`pQ~)1^+J13@ZM`~|?iKYN7Ey;MN>+*K<;|(KYc+;mI33<ckqxtiJp2yxOct-l0a->IdRcrNjv{wqL3}7lvaBME()nC>?fX$&)O-;X+TG-
p5~FCZwGTN~p2J*+ovv@H(HA#)BAQp245wcmqQI!lPiC3tPY$#`KkRo{rgxL)Ny$xqr!B>evW$<ueMN-I1~<8iQQ3or#QEmpK0A;+-
5gv|m>o^uZ&}v8{r|eLL#(@XTvJ@#Q;c3q5|xn*;|rf^vhQO34(v19nswld7;d$B+?{TR9$2>dp2hOKxt33r8pac4GM<<x<B7BJSj}nj$HRDZwwE*+LM*H9kG;UZ43!&pX}LuhA1JzJZu3Vp*5vw^k
-4^ixVf&+>P7!%F}A48^v3tB5t!hqLjM*t*>0XKPmkI1w9Hnbaj}vxYn0|$qmnL`ATF#G*f2hqr?hzMv@bq21vkGAho?ui8(&pl@GmhDBaH
"""
