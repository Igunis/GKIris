/* Intentionally tiny negative controls for the B0/B1 baselines. */
static const struct file_operations live_fops = {
    .unlocked_ioctl = shared_handler,
    .compat_ioctl = NULL,
};
static const struct file_operations orphan_fops = {
    .unlocked_ioctl = shared_handler,
};
#if 0
static const struct file_operations literal_dead_fops = {
    .unlocked_ioctl = dead_handler,
};
#endif
#ifdef CONFIG_OFF
static const struct file_operations disabled_fops = {
    .unlocked_ioctl = disabled_handler,
};
#endif
#ifdef CONFIG_MOD_MODULE
static const struct file_operations module_fops = {
    .unlocked_ioctl = module_handler,
};
#endif
#ifdef CONFIG_MOD
static const struct file_operations module_base_fops = {
    .unlocked_ioctl = module_base_handler,
};
#endif
#if IS_ENABLED(CONFIG_LIVE)
static const struct file_operations expression_fops = {
    .unlocked_ioctl = expression_handler,
};
#endif
#if CONFIG_LIVE
static const struct file_operations bare_fops = {
    .unlocked_ioctl = bare_handler,
};
#endif
