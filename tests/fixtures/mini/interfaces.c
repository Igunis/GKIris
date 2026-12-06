#include "config.h"
#include "interfaces.h"
static int effect;
static long live_ioctl(void *f, unsigned int c, unsigned long a) {
    switch (c) {
    case DEMO_GET:
        effect++;
        return 0;
    case DEMO_SET:
        effect += 2;
        return 0;
    default:
        return -25;
    }
}
static long empty_ioctl(void *f, unsigned int c, unsigned long a) { return -25; }
static int callback(void *p) { effect++; return 0; }
static const struct file_operations demo_fops = {
    .unlocked_ioctl = live_ioctl,
#ifdef CONFIG_EXTRA
    .compat_ioctl = live_ioctl,
#else
    .compat_ioctl = NULL,
#endif
};
static const struct file_operations orphan_fops = { .unlocked_ioctl = empty_ioctl };
static struct miscdevice demo = { .name = "demo", .fops = &demo_fops };
static const struct proc_ops demo_proc = { .proc_ioctl = live_ioctl, .proc_compat_ioctl = live_ioctl };
static const struct seq_operations demo_seq = { .show = callback };
static const struct device_attribute attribute = { .show = callback, .store = callback };
static const struct attribute_group group = { .attrs = &attribute };
static const struct configfs_attribute config_attr = { .show = callback };
static const struct config_item_type config_type = { .ct_attrs = &config_attr };
static struct configfs_subsystem config_subsys = { .type = &config_type };
static const struct ctl_table controls[] = { { .procname = "demo", .proc_handler = callback } };
static const struct genl_ops gen_ops[] = { { .doit = callback, .dumpit = callback } };
static const struct genl_family gen_family = { .name = "demo", .ops = gen_ops };
static const struct netlink_kernel_cfg nl_cfg = { .input = callback };
static const struct proto_ops socket_ops = { .ioctl = live_ioctl, .connect = callback };
static const struct inet_protosw protocol = { .type = 1, .protocol = 6, .ops = &socket_ops };
static const struct net_proto_family socket_family = { .family = 2, .create = callback };
static const struct block_device_operations disk_ops = { .ioctl = live_ioctl };
static struct gendisk disk;
static const struct file_system_type fs_type = { .name = "demo", .init_fs_context = callback };
static int register_wrapped(struct miscdevice *device) { return misc_register(device); }
static int setup(void) {
#ifdef CONFIG_REGISTER
    register_wrapped(&demo);
#endif
    proc_create("demo", 0, NULL, &demo_proc);
    debugfs_create_file("demo", 0, NULL, NULL, &demo_fops);
    seq_open(NULL, &demo_seq);
    sysfs_create_group(NULL, &group);
    configfs_register_subsystem(&config_subsys);
    register_sysctl("demo", controls);
    genl_register_family(&gen_family);
    netlink_kernel_create(NULL, 0, &nl_cfg);
    inet_register_protosw(&protocol);
    sock_register(&socket_family);
    disk.fops = &disk_ops;
    add_disk(&disk);
    register_filesystem(&fs_type);
    anon_inode_getfd("demo", &demo_fops, NULL, 0);
    return 0;
}
module_init(setup);
