/* Baseline 4:2:2 JPEG coefficient codec: decode_coefs() -> quantized coefs [n][4][64] (zigzag, DC absolute);
   encode() re-emits a scan with the same Huffman tables. decode+encode is bit-exact on camera files, so
   real data passes through repair untouched while gaps/floating fragments are edited at coefficient level. */
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
typedef struct { int maxcode[18]; int valptr[17]; int mincode[17]; uint8_t vals[256]; uint16_t ecode[256]; uint8_t esize[256]; } HT;
static HT ht[4];
static int nblk=4; static int bcomp[4]={0,0,1,2}, bdc[4]={0,0,1,1}, bac[4]={2,2,3,3};
void set_table(int idx,const uint8_t* bits,const uint8_t* vals){
  HT* t=&ht[idx]; int code=0,k=0; memset(t->esize,0,256);
  for(int l=1;l<=16;l++){ t->valptr[l]=k; t->mincode[l]=code;
    for(int i=0;i<bits[l-1];i++){ t->ecode[vals[k+i]]=code+i; t->esize[vals[k+i]]=l; }
    code+=bits[l-1]; k+=bits[l-1]; t->maxcode[l]= bits[l-1]? code-1 : -1; code<<=1; }
  memcpy(t->vals,vals,256);
}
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
/* coefs out: [n][4][64] zigzag order, DC absolute */
int decode_coefs(const uint8_t* buf,int len,int startbit,int* dcpred,int maxmcu,int16_t* out,int* out_pos,int* status){
  BR r={buf,len,startbit>>3,startbit&7,0}; int n=0; int pred[3]={dcpred[0],dcpred[1],dcpred[2]};
  while(n<maxmcu){
    int save[3]={pred[0],pred[1],pred[2]}; out_pos[n]=r.p*8+r.bit;
    int16_t* o=out+(long)n*256; memset(o,0,512);
    for(int j=0;j<nblk;j++){
      int s=decode_sym(&r,&ht[bdc[j]]); if(s<0){*status= s==-2?4:r.stop; goto fail;}
      if(s>11){*status=4;goto fail;}
      int d=receive(&r,s); if(r.stop){*status=r.stop;goto fail;}
      pred[bcomp[j]]+=d; o[j*64]=pred[bcomp[j]];
      for(int k=1;k<64;){
        int rs=decode_sym(&r,&ht[bac[j]]); if(rs<0){*status= rs==-2?4:r.stop; goto fail;}
        int rr=rs>>4, ss=rs&15;
        if(ss==0){ if(rr==15){k+=16; if(k>64){*status=5;goto fail;} continue;} break; }
        if(ss>10){*status=4;goto fail;}
        k+=rr; if(k>63){*status=5;goto fail;}
        int v=receive(&r,ss); if(r.stop){*status=r.stop;goto fail;}
        o[j*64+k]=v; k++;
      }
    }
    n++; continue;
fail:
    pred[0]=save[0];pred[1]=save[1];pred[2]=save[2];
    dcpred[0]=pred[0];dcpred[1]=pred[1];dcpred[2]=pred[2]; out_pos[n]=r.p*8+r.bit; return n;
  }
  *status=0; dcpred[0]=pred[0];dcpred[1]=pred[1];dcpred[2]=pred[2]; out_pos[n]=r.p*8+r.bit; return n;
}
/* encoder */
typedef struct { uint8_t* o; long cap; long n; uint32_t acc; int nb; int err; } BW;
static void putbits(BW* w,uint32_t v,int s){
  for(int i=s-1;i>=0;i--){ w->acc=(w->acc<<1)|((v>>i)&1); w->nb++;
    if(w->nb==8){ uint8_t c=w->acc&0xFF; if(w->n+2>=w->cap){w->err=1;return;} w->o[w->n++]=c; if(c==0xFF) w->o[w->n++]=0; w->nb=0; w->acc=0; } }
}
static int csize(int v){ if(v<0)v=-v; int s=0; while(v){s++;v>>=1;} return s; }
static void emit(BW* w,HT* t,int sym){ if(!t->esize[sym]){ w->err=2; return;} putbits(w,t->ecode[sym],t->esize[sym]); }
static void emitval(BW* w,int v,int s){ if(v<0) v+= (1<<s)-1; putbits(w,(uint32_t)v,s); }
long encode(const int16_t* coefs,int nmcu,uint8_t* out,long cap){
  BW w={out,cap,0,0,0,0}; int pred[3]={0,0,0};
  for(int n=0;n<nmcu;n++) for(int j=0;j<nblk;j++){
    const int16_t* b=coefs+(long)n*256+j*64; HT* dc=&ht[bdc[j]]; HT* ac=&ht[bac[j]];
    int diff=b[0]-pred[bcomp[j]]; pred[bcomp[j]]=b[0]; int s=csize(diff); if(s>11) s=11;
    emit(&w,dc,s); if(s) emitval(&w,diff,s);
    int run=0;
    for(int k=1;k<64;k++){ int v=b[k]; if(v==0){run++;continue;}
      while(run>15){ emit(&w,ac,0xF0); run-=16; }
      int ss=csize(v); if(ss>10) ss=10; emit(&w,ac,(run<<4)|ss); emitval(&w,v,ss); run=0; }
    if(run) emit(&w,ac,0x00);
    if(w.err) return -w.err;
  }
  if(w.nb){ putbits(&w,(1u<<(8-w.nb))-1,8-w.nb); }
  return w.err? -w.err : w.n;
}
