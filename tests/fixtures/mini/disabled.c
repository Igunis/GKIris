#include "interfaces.h"
static long disabled_ioctl(void *f, unsigned int c, unsigned long a) { return 0; }
static const struct file_operations disabled_fops = { .unlocked_ioctl = disabled_ioctl };
static struct miscdevice disabled_dev = { .name = "disabled", .fops = &disabled_fops };
static int disabled_init(void) { return misc_register(&disabled_dev); }
module_init(disabled_init);
