/* The Apple TV import's web page and upload (host_tv_upload.m), and the status it shares with the import and the setup
   screen (host_tv_import.m). */
#ifndef HALO_HOST_TV_UPLOAD_H
#define HALO_HOST_TV_UPLOAD_H
#import <Foundation/Foundation.h>

enum import_state {import_waiting,import_receiving,import_extracting,import_done,import_failed};

struct host_tv_status {
    enum import_state state;
    uint64_t done,total;
    unsigned serial;   /* changes with every host_tv_status_set */
};
/* Any thread. A nil message keeps the one before. */
void host_tv_status_set(enum import_state state,uint64_t done,uint64_t total,NSString *message);
/* An import copying this file of the image, a name that may be any bytes. */
void host_tv_status_importing(const char *file,uint64_t done,uint64_t total);
/* The status now; returns its message. */
NSString *host_tv_status(struct host_tv_status *out);

/* The port the page is served at, unless it is taken. */
#define HOST_TV_UPLOAD_PORT "8080"
/* Serves the page, and stores an upload at `path`; `received` is called on the server's queue with each complete one. */
void host_tv_upload_start(NSString *path,const char *port,void (^received)(void));
void host_tv_upload_stop(void);
/* The code to show on the TV, which too many wrong ones change, and the page's address (nil while there is no network). */
NSString *host_tv_upload_code(void);
NSString *host_tv_upload_url(void);
#endif
