/* SPDX-License-Identifier: GPL-2.0-only
 * Read-only parsing of the single U-Boot environment block.
 *
 * The F7005 keeps its env at 0x280000: 128 KiB, standard little-endian CRC
 * over bytes[4..], no envver marker. Nothing here writes the block; the
 * recovery image must never be able to overwrite the MAC. */
#include "internal.h"
#define ENV_SIZE 0x20000u

static size_t text_len(const char *p) {size_t n=0;while(p[n])n++;return n;}
static int same(const char *a,const char *b) {while(*a&&*a==*b){a++;b++;}return *a==*b;}
static int starts(const char *p,const char *q) {
    while(*q)if(*p++!=*q++)return 0;
    return 1;
}
static int all_byte(const uint8_t *p,size_t n,uint8_t v) {
    while(n--)if(*p++!=v)return 0;
    return 1;
}
/* Value of key in the block, or 0 when absent. */
static const char *value(const uint8_t *blk,const char *key,size_t klen) {
    const char *p=(const char *)blk+4,*end=(const char *)blk+ENV_SIZE;
    while(p<end&&*p) {
        if(starts(p,key)&&p[klen]=='=')return p+klen+1;
        p+=text_len(p)+1;
    }
    return 0;
}
int bw_env_check_at(const struct bw_port *p,uint32_t off,void *work,size_t work_bytes,
                    struct bw_env_status *st,int require_envver,char error[BW_ERROR_SIZE]) {
    uint8_t *buf=work;uint32_t stored;
    if(!p||!p->read||!st||!buf||work_bytes<ENV_SIZE)return bw_fail(error,"env check needs a 128 KiB read buffer");
    if(p->read(p->context,off,buf,ENV_SIZE))return bw_fail(error,"env block read failed");
    bw_zero(st,sizeof(*st));
    if(all_byte(buf,ENV_SIZE,0xff)||all_byte(buf,ENV_SIZE,0x00)) {
        st->needs_repair=1;return 0;
    }
    stored=bw_le32(buf);
    st->crc_stored=stored;st->crc_calc=bw_crc32(buf+4,ENV_SIZE-4);
    st->crc_ok=stored==st->crc_calc;
    {const char *v=value(buf,"envver",6);
     st->version_ok=require_envver?(v&&same(v,"1")):1;}
    {const char *m=value(buf,"ethaddr",7);
     if(m&&text_len(m)>=17)bw_copy(st->ethaddr,m,17);}
    st->needs_repair=!st->crc_ok||!st->version_ok;
    return 0;
}
int bw_env_check(const struct bw_port *p,void *work,size_t work_bytes,
                 struct bw_env_status *st,char error[BW_ERROR_SIZE]) {
    return bw_env_check_at(p,BW_ENV_F7005_OFFSET,work,work_bytes,st,0,error);
}
