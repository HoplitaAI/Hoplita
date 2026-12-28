'use strict';const NL=4;const LIGHT=`const vec3 FIRE=vec3(1.,.56,.25);
vec3 tm(vec3 c){float m=max(c.r,max(c.g,c.b));return c*1.22/(1.+.72*m);}
uniform vec4 uL[${NL}];uniform vec3 uC[${NL}];uniform vec3 uE;uniform float uA;
vec3 one(vec3 p,vec3 n,float wrap,vec4 l,vec3 c){vec3 d=l.xyz-p;float r2=dot(d,d),k=l.w/(1.+r2*.16+r2*r2*.0016);return c*k*max(0.,(dot(n,d)/sqrt(r2+.01)+wrap)/(1.+wrap));}
vec3 lit(vec3 p,vec3 n,float wrap,vec3 fire){vec3 s=fire+uA*vec3(.075,.125,.190)*(.45+.55*max(0.,n.y))+vec3(.30,.47,.68)*pow(max(0.,dot(n,normalize(vec3(-.5,.62,-.6)))),1.4);
for(int i=0;i<${NL};i++)s+=one(p,n,wrap,uL[i],uC[i]);return s;}`;const POSE=`layout(location=0)in vec3 aP;layout(location=1)in vec3 aN;layout(location=2)in vec3 aC;layout(location=3)in float aK;layout(location=4)in float aS;
layout(location=5)in vec4 iA;layout(location=6)in vec4 iB;layout(location=7)in vec3 iT;layout(location=8)in vec4 iF;uniform mat4 uM;uniform float uT,uK;
mat2 R(float a){float c=cos(a),s=sin(a);return mat2(c,s,-s,c);}
void pose(out vec3 p,out vec3 n){p=aP;n=aN;bool aim=iA.w>1.5;float run=aim?0.:iB.x,ph=iB.y;
 // Who shoots, and the arrow: iB is how high it points and how far it is drawn; over 1.5, it has gone.
 // For the arrow in the air, how large.
 if(aim){float gone=step(1.5,ph),pull=.42*(gone>.5?0.:ph);
  if(aK==8.)p*=iB.y;
  if(aK==9.)p.z-=pull*(1.-abs(p.y-1.5)/.72);
  if(aK==10.)p.z-=.42*min(ph,1.)*clamp(length(p.xz-vec2(-.17,-.20))/.26,0.,1.);
  if(aK==11.){p.z-=pull;if(gone>.5)p=vec3(0.,1.2,0.);}
  vec2 o=aK==8.?vec2(0.):vec2(1.46,0.);if(aK==3.||aK>7.5){p.yz=R(-iB.x)*(p.yz-o)+o;n.yz=R(-iB.x)*n.yz;}}
 if(aK==1.||aK==2.){float q=ph+(aK==1.?0.:3.1416),a=sin(q)*.85*run,k=run*(.25+1.15*max(0.,cos(q)));if(p.y<.5){vec2 v=R(k)*(p.yz-vec2(.5,0.));p.yz=v+vec2(.5,0.);n.yz=R(k)*n.yz;}p.yz=R(-a)*(p.yz-vec2(.95,0.))+vec2(.95,0.);n.yz=R(-a)*n.yz;}
 if(aK==5.){float d=(1.47-p.y)/1.12;p.z-=d*d*(.75*run+.05*sin(uT*1.3+iA.w*7.)+.06*run*sin(ph*2.+p.x*8.));p.x+=d*.05*sin(uT*1.1+iA.w*5.+p.y*4.);p.y+=d*d*.38*run;}
 if(aK==6.&&p.y<1.75&&p.z<0.)p.z-=.25*run*(1.75-p.y);
 if(run<.5&&!aim){float b=sin(uT*1.4+iA.w*9.)*.006;if(p.y>1.&&aK!=3.)p.y+=b;if(p.y>1.55&&aK!=3.){mat2 h=R(sin(uT*.35+iA.w*20.)*.22);p.xz=h*p.xz;n.xz=h*n.xz;}}
 p.yz=R(.20*run)*p.yz;p.y+=run*.07*abs(sin(ph));
 float c=cos(iA.w>9.?0.:iB.z),s=sin(iA.w>9.?0.:iB.z);p=vec3(p.x*c+p.z*s,p.y,-p.x*s+p.z*c);n=vec3(n.x*c+n.z*s,n.y,-n.x*s+n.z*c);p=p*uK+iA.xyz;}
vec3 tone(vec3 c){return c.r>8.5?mix(iT,vec3(1.),.45)*1.5:c.r>7.5?mix(vec3(.50,.09,.09),iT,.28):c;}`;const FS=`#version 300 es
precision mediump float;in vec4 vC;out vec4 o;void main(){vec2 q=gl_PointCoord*2.-1.;float d=dot(q,q);if(d>1.)discard;o=vec4(vC.rgb,1.)*vC.a;}`;const FSs=`#version 300 es
precision mediump float;in vec4 vC;out vec4 o;void main(){o=vec4(vC.rgb,1.);}`;const FSg=`#version 300 es
precision mediump float;in vec4 vC;out vec4 o;void main(){vec2 q=gl_PointCoord*2.-1.;float d=dot(q,q);if(d>1.)discard;float k=1.-d;o=vec4(vC.rgb*vC.a*k*k,0.);}`;const VSsolid=`#version 300 es
precision highp float;${POSE}${LIGHT}out vec4 vC;void main(){vec3 p,n;pose(p,n);p-=n*.012;vec3 c=tone(aC);gl_Position=uM*vec4(p,1.);float fog=exp(-distance(uE,p)*.012);vec3 v=normalize(uE-p),r=reflect(-v,n);float m=step(.88,c.r)*step(.3,c.g);vec3 g=c*lit(p,n,.1,one(p,n,.1,iF,FIRE))*mix(.42,.22,m)+m*c*lit(p,r,-.55,one(p,r,-.55,iF,FIRE))*1.1;vC=vec4(aK==7.?vec3(0.):tm(g)*fog*iB.w,1.);}`;const VSpts=`#version 300 es
precision highp float;${POSE}${LIGHT}uniform float uH,uP,uZ;out vec4 vC;void main(){vec3 p,n;pose(p,n);vec3 c=tone(aC),v=uE-p;float d=length(v);gl_Position=uM*vec4(p+v/d*.012,1.);
 float f=dot(n,v)/d;float fog=exp(-d*.012);if(aK==7.){vC=vec4(mix(iT,vec3(1.),.35)*smoothstep(.55,1.,iB.w)*1.1,1.);gl_PointSize=max(1.6*uP,uH*.013*uZ/d);if(iB.w<.6)gl_PointSize=0.;return;}
 vec3 h=normalize(v/d+normalize(vec3(-.5,.62,-.6)));vec3 l=lit(p,n,.15,one(p,n,.15,iF,FIRE));float sp=c.r>.88?1.6:1.;vC=vec4(tm(c*l*1.5*sp*(.35+1.1*aS*aS))*fog*iB.w,1.);gl_PointSize=f<.02?0.:max(1.0*uP,uH*(.0085+.0055*aS)*uZ/d);if(f<.02)gl_Position=vec4(2.,2.,2.,1.);}`;const VSland=`#version 300 es
precision highp float;layout(location=0)in vec3 aP;layout(location=1)in vec3 aN;layout(location=2)in float aS;layout(location=3)in float aF;uniform mat4 uM;uniform float uH,uP,uSol,uT;${LIGHT}out vec4 vC;
void main(){vec3 v=uE-aP;float d=length(v);gl_Position=uM*vec4(aP,1.);vec3 l=lit(aP,aN,.35,FIRE*aF*(.55+.45*uA)*(.93+.05*sin(uT*9.+aP.x*.3)+.04*sin(uT*15.7+aP.z*.3)));float fog=exp(-d*.012);vec3 c=mix(vec3(.60,.62,.50),vec3(.75,.60,.42),fract(aS*7.));
 if(uSol>.5){vC=vec4(tm(vec3(.50,.52,.46)*l*.30)*fog+vec3(.026,.052,.072)*(1.-fog),1.);return;}
 vC=vec4(tm(c*l*(.62+1.9*aS*aS))*fog+vec3(.03,.05,.07)*(1.-fog)*aS,1.);gl_PointSize=max(1.*uP,uH*(.011+.017*aS*aS)/d);}`;const VSfire=`#version 300 es
precision highp float;layout(location=0)in vec4 aR;layout(location=1)in vec4 iA;layout(location=2)in vec4 iB;uniform mat4 uM;uniform float uT,uH;uniform vec3 uE;out vec4 vC;
void main(){float k=iA.w,big=aR.w;float sp=big>.93?.22:.75+.5*aR.y;float u=fract(uT*sp+aR.x);vec3 p;float a=aR.z*6.283;
 if(big>.93){float r=.2+.5*aR.y;p=vec3(cos(a+u*2.+sin(uT+aR.x*9.)*.6)*r*(1.+u*1.6),u*(3.2+2.5*aR.y)*(1.+iB.x*1.4),sin(a+u*2.)*r*(1.+u*1.6));vC=vec4(1.,.45,.12,(1.-u)*1.0*smoothstep(0.,.1,u));gl_PointSize=uH*.030/distance(uE,iA.xyz)*sqrt(k)+1.;}
 else{float r=sqrt(aR.y)*.42*pow(1.-u,1.25)+.03;float w=sin(uT*5.+aR.x*30.+u*6.)*.07*u;p=vec3(cos(a)*r+w+iB.y*u*.7,u*(1.15+.75*(1.-aR.y))*(1.+iB.x*.7),sin(a)*r+w+iB.z*u*.7);float h=1.-u;vC=vec4(mix(vec3(1.,.16,.03),vec3(1.,.62,.22),h*h),.30*h*smoothstep(0.,.08,u));gl_PointSize=uH*.34*(.35+.65*h)/distance(uE,iA.xyz)*k;}
 vC.a*=step(.02,k);p=p*k+iA.xyz;gl_Position=uM*vec4(p,1.);}`;const VSspk=`#version 300 es
precision highp float;layout(location=0)in vec4 aP;layout(location=1)in vec4 aC;uniform mat4 uM;uniform float uH;uniform vec3 uE;out vec4 vC;void main(){gl_Position=uM*vec4(aP.xyz,1.);vC=aC;gl_PointSize=aP.w<0.?-aP.w*uH/900.:max(uH/420.,uH*aP.w/distance(uE,aP.xyz));}`;