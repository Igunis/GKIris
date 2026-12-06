#define NULL ((void *)0)
#define module_init(fn)
#define module_platform_driver(driver)
typedef long (*ioctl_fn)(void *, unsigned int, unsigned long);
struct demo_arg { int value; };
#define DEMO_GET _IOR('D', 1, struct demo_arg)
#define DEMO_SET _IOW('D', 2, struct demo_arg)
struct file_operations { ioctl_fn unlocked_ioctl; ioctl_fn compat_ioctl; int (*open)(void *); };
struct miscdevice { const char *name; const struct file_operations *fops; };
struct cdev { const struct file_operations *ops; };
struct block_device_operations { ioctl_fn ioctl; ioctl_fn compat_ioctl; };
struct gendisk { const struct block_device_operations *fops; };
struct proto_ops { ioctl_fn ioctl; ioctl_fn compat_ioctl; int (*connect)(void *); };
struct net_proto_family { int family; int (*create)(void *); };
struct inet_protosw { int type; int protocol; const struct proto_ops *ops; };
struct proc_ops { ioctl_fn proc_ioctl; ioctl_fn proc_compat_ioctl; int (*proc_open)(void *); };
struct seq_operations { int (*show)(void *); };
struct device_attribute { int (*show)(void *); int (*store)(void *); };
struct configfs_attribute { int (*show)(void *); int (*store)(void *); };
struct attribute_group { const struct device_attribute *attrs; };
struct config_item_type { const struct configfs_attribute *ct_attrs; };
struct configfs_subsystem { const struct config_item_type *type; };
struct ctl_table { const char *procname; int (*proc_handler)(void *); };
struct genl_ops { int (*doit)(void *); int (*dumpit)(void *); };
struct genl_family { const char *name; const struct genl_ops *ops; };
struct netlink_kernel_cfg { int (*input)(void *); };
struct platform_driver { int (*probe)(void *); };
struct file_system_type { const char *name; int (*init_fs_context)(void *); };
extern int misc_register(struct miscdevice *);
extern void cdev_init(struct cdev *, const struct file_operations *);
extern int cdev_add(struct cdev *, int, int);
extern int anon_inode_getfd(const char *, const struct file_operations *, void *, int);
extern int replace_fops(void *, const struct file_operations *);
extern int proc_create(const char *, int, void *, const struct proc_ops *);
extern int debugfs_create_file(const char *, int, void *, void *, const struct file_operations *);
extern int seq_open(void *, const struct seq_operations *);
extern int device_create_file(void *, const struct device_attribute *);
extern int sysfs_create_group(void *, const struct attribute_group *);
extern int configfs_register_subsystem(struct configfs_subsystem *);
extern int genl_register_family(const struct genl_family *);
extern int sock_register(const struct net_proto_family *);
extern int inet_register_protosw(const struct inet_protosw *);
extern int add_disk(struct gendisk *);
extern int netlink_kernel_create(void *, int, const struct netlink_kernel_cfg *);
extern int register_filesystem(const struct file_system_type *);
#ifdef CONFIG_SYSCTL
extern void *register_sysctl(const char *, const struct ctl_table *);
#else
static inline void *register_sysctl(const char *p, const struct ctl_table *t) { return NULL; }
#endif
