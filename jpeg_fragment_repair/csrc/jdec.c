/* Baseline 4:2:2 (H2V1) JPEG entropy decoder for reassembly scoring.
   decode(): Huffman-decodes MCUs from any bit offset with a given DC predictor, stops at the first
   invalid code / marker and reports why (status 0 ok-limit,1 end of buffer,2 EOI,3 bad marker,4 bad code,5 coef overflow).
   Per MCU it emits ES=68 floats: pixel edges of both Y blocks (top/bottom row, left/right col) + Y/Cb/Cr DC.
   score_cands(): for a seam, tries every candidate cluster as the continuation and scores pixel-edge
   continuity against the MCU row above (+ thumbnail agreement if set_thumb was called). */
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <math.h>
typedef struct { int maxcode[18]; int valptr[17]; int mincode[17]; uint8_t vals[256]; } HT;
static HT ht[4];
static int nblk=4; static int bcomp[4]={0,0,1,2}, bdc[4]={0,0,1,1}, bac[4]={2,2,3,3}, bq[4]={0,0,1,1};
static int qt[2][64]; /* natural order */
static const int zz[64]={0,1,8,16,9,2,3,10,17,24,32,25,18,11,4,5,12,19,26,33,40,48,41,34,27,20,13,6,7,14,21,28,35,42,49,56,57,50,43,36,29,22,15,23,30,37,44,51,58,59,52,45,38,31,39,46,53,60,61,54,47,55,62,63};
static float cs[8][8]; static int inited=0;
static void init(){ if(inited)return; for(int x=0;x<8;x++)for(int u=0;u<8;u++){ float c=u?1.0f:(float)M_SQRT1_2; cs[x][u]=c*cosf((2*x+1)*u*(float)M_PI/16)/2; } inited=1; }
void set_table(int idx,const uint8_t* bits,const uint8_t* vals){
  HT* t=&ht[idx]; int code=0,k=0;
  for(int l=1;l<=16;l++){ t->valptr[l]=k; t->mincode[l]=code; code+=bits[l-1]; k+=bits[l-1]; t->maxcode[l]= bits[l-1]? code-1 : -1; code<<=1; }
  memcpy(t->vals,vals,256);
}
void set_qt(int id,const uint8_t* q){ for(int i=0;i<64;i++) qt[id][zz[i]]=q[i]; }
typedef struct { const uint8_t* b; int len; int p; int bit; int stop; } BR;
static inline int getbit(BR* r){
  if(r->p>=r->len){ r->stop=1; return 0; }
  uint8_t c=r->b[r->p];
  if(c==0xFF && r->bit==0){ if(r->p+1>=r->len){r->stop=1;return 0;} uint8_t n=r->b[r->p+1]; if(n==0xD9){r->stop=2;return 0;} if(n!=0){r->stop=3;return 0;} }
  int v=(c>>(7-r->bit))&1;
  if(++r->bit==8){ r->bit=0; r->p += (c==0xFF)?2:1; }
  return v;
}
static inline int decode_sym(BR* r,HT* t){ int code=0;
  for(int l=1;l<=16;l++){ code=(code<<1)|getbit(r); if(r->stop) return -1; if(code<=t->maxcode[l]) return t->vals[t->valptr[l]+code-t->mincode[l]]; }
  return -2; }
static inline int receive(BR* r,int s){ int v=0; for(int i=0;i<s;i++) v=(v<<1)|getbit(r); if(s && v<(1<<(s-1))) v-=(1<<s)-1; return v; }
/* edge output per MCU: 2 Y blocks x {top row 8, bottom row 8, left col 8, right col 8} = 64 floats ; plus chroma DC 2 floats -> stride 66 */
#define ES 68
static void edges(const float* F,float* out){ /* F natural order [v*8+u] */
  float g[8];
  for(int which=0;which<2;which++){ int y= which?7:0;
    for(int u=0;u<8;u++){ float s=0; for(int v=0;v<8;v++) s+=cs[y][v]*F[v*8+u]; g[u]=s; }
    for(int x=0;x<8;x++){ float s=0; for(int u=0;u<8;u++) s+=cs[x][u]*g[u]; out[which*8+x]=s; } }
  for(int which=0;which<2;which++){ int x= which?7:0;
    for(int v=0;v<8;v++){ float s=0; for(int u=0;u<8;u++) s+=cs[x][u]*F[v*8+u]; g[v]=s; }
    for(int y=0;y<8;y++){ float s=0; for(int v=0;v<8;v++) s+=cs[y][v]*g[v]; out[16+which*8+y]=s; } }
}
int decode(const uint8_t* buf,int len,int startbit,int* dcpred,int maxmcu,int* out_pos,float* out_e,int* status){
  init(); BR r={buf,len,startbit>>3,startbit&7,0}; int n=0; int pred[3]={dcpred[0],dcpred[1],dcpred[2]};
  float F[64];
  while(n<maxmcu){
    int save[3]={pred[0],pred[1],pred[2]};
    out_pos[n]=r.p*8+r.bit;
    for(int j=0;j<nblk;j++){
      memset(F,0,sizeof F);
      int s=decode_sym(&r,&ht[bdc[j]]); if(s<0){*status= s==-2?4:r.stop; goto fail;}
      if(s>11){*status=4;goto fail;}
      int d=receive(&r,s); if(r.stop){*status=r.stop;goto fail;}
      pred[bcomp[j]]+=d; F[0]=pred[bcomp[j]]*qt[bq[j]][0];
      for(int k=1;k<64;){
        int rs=decode_sym(&r,&ht[bac[j]]); if(rs<0){*status= rs==-2?4:r.stop; goto fail;}
        int rr=rs>>4, ss=rs&15;
        if(ss==0){ if(rr==15){k+=16; if(k>64){*status=5;goto fail;} continue;} break; }
        if(ss>10){*status=4;goto fail;}
        k+=rr; if(k>63){*status=5;goto fail;}
        int v=receive(&r,ss); if(r.stop){*status=r.stop;goto fail;}
        F[zz[k]]=(float)v*qt[bq[j]][zz[k]]; k++;
      }
      if(out_e){ if(j<2){ edges(F,out_e+(long)n*ES+j*32); out_e[(long)n*ES+66+j]=F[0]/8.0f;} else out_e[(long)n*ES+64+(j-2)]=F[0]/8.0f; }
    }
    n++; continue;
fail:
    pred[0]=save[0];pred[1]=save[1];pred[2]=save[2];
    dcpred[0]=pred[0];dcpred[1]=pred[1];dcpred[2]=pred[2]; out_pos[n]=r.p*8+r.bit; return n;
  }
  *status=0; dcpred[0]=pred[0];dcpred[1]=pred[1];dcpred[2]=pred[2]; out_pos[n]=r.p*8+r.bit; return n;
}
/* seam cost of MCU i (edges e_i) against MCU above (ea) and MCU left (el, may be null)  */
static double mcu_cost(const float* e,const float* ea,const float* el){
  double s=0; int c=0;
  for(int j=0;j<2;j++){ const float* top=e+j*32; const float* bot=ea+j*32+8;
    for(int x=0;x<8;x++){ s+=fabsf(top[x]-bot[x]); c++; } }
  if(el){ /* left edge of block0 vs right edge of left MCU block1 */
    const float* l=e+16; const float* rr=el+32+24; for(int y=0;y<8;y++){ s+=fabsf(l[y]-rr[y]); c++; } }
  s/=c;
  s+= 0.5*(fabsf(e[64]-ea[64])+fabsf(e[65]-ea[65]));
  return s;
}
static const float* TH=0; static int TW=160,THH=120; static float TWT=0; static int g_rows=486;
void set_rows(int r){ g_rows=r; }
void set_thumb(const float* t,int w,int h,float wt){ TH=t; TW=w; THH=h; TWT=wt; }
static double thumb_cost(const float* e,int absm,int mpr){
  if(!TH) return 0; int row=absm/mpr, col=absm%mpr;
  int tx=(int)((col*16+8)*(double)TW/(mpr*16)); int ty=(int)((row*8+4)*(double)THH/(g_rows*8));
  if(tx>=TW)tx=TW-1; if(ty>=THH)ty=THH-1;
  const float* t=TH+((long)ty*TW+tx)*3;
  double y=(e[66]+e[67])/2+128, cb=e[64]+128, cr=e[65]+128;
  return fabs(y-t[0])+0.5*fabs(cb-t[1])+0.5*fabs(cr-t[2]);
}
void thumb_each(const float* E,int n,int mpr,double* out){ for(int i=0;i<n;i++) out[i]=thumb_cost(E+(long)i*ES,i,mpr); }
double cost_range(const float* E,int from,int to,int mpr){ double s=0; for(int i=from;i<to;i++) s+=mcu_cost(E+(long)i*ES,E+(long)(i-mpr)*ES,(i%mpr)?E+(long)(i-1)*ES:0); return to>from? s/(to-from):0; }
void cost_each(const float* E,int n,int mpr,double* out){ for(int i=0;i<n;i++) out[i]= i<mpr?0: mcu_cost(E+(long)i*ES,E+(long)(i-mpr)*ES,(i%mpr)?E+(long)(i-1)*ES:0); }
/* candidates: refE = edges for MCUs m0-mpr..m0-1 ; m0 = abs MCU index of seam MCU */
void score_cands(const uint8_t* tail,int tlen,int startbit,const int* pred0,int m0,int mpr,int nmcu_total,const float* refE,
                 const uint8_t* base,long CL,int ncl_total,int ncand,const int* cands,int nfollow,int maxmcu,
                 double* out_score,double* out_tscore,int* out_n,int* out_st){
  int bufmax=tlen+CL*nfollow+2; uint8_t* buf=malloc(bufmax);
  int* pos=malloc(sizeof(int)*(maxmcu+2)); float* E=malloc(sizeof(float)*ES*(long)(mpr+maxmcu+2));
  memcpy(buf,tail,tlen); memcpy(E,refE,sizeof(float)*ES*mpr);
  for(int ci=0;ci<ncand;ci++){
    int c=cands[ci]; int len=tlen;
    for(int f=0;f<nfollow && c+f<ncl_total;f++){ memcpy(buf+len,base+(long)(c+f)*CL,CL); len+=CL; }
    int pr[3]={pred0[0],pred0[1],pred0[2]}; int st=0;
    int lim=maxmcu; if(m0+lim>nmcu_total) lim=nmcu_total-m0;
    int n=decode(buf,len,startbit,pr,lim,pos,E+(long)mpr*ES,&st);
    double s=0,ts=0; int cnt=0;
    for(int i=1;i<n;i++){ int ai=mpr+i; int absm=m0+i;
      s+=mcu_cost(E+(long)ai*ES,E+(long)(ai-mpr)*ES,(absm%mpr)?E+(long)(ai-1)*ES:0); ts+=thumb_cost(E+(long)ai*ES,absm,mpr); cnt++; }
    out_score[ci]= cnt? s/cnt:1e9; out_tscore[ci]= cnt? ts/cnt:1e9; out_n[ci]=n; out_st[ci]=st;
  }
  free(buf);free(pos);free(E);
}
