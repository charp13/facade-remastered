#include <stdio.h>
int engine_main(const char *file);
int main(int c, char **v) { setvbuf(stdout, 0, _IONBF, 0); return engine_main(c > 1 ? v[1] : "picture.bmp"); }
