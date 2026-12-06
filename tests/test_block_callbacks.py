import tempfile
import unittest
from pathlib import Path

from gki_surface.analysis import Analyzer
from gki_surface.build import import_build
from gki_surface.source import index_tree


class BlockCallbackTests(unittest.TestCase):
    def analyze_source(self, source):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "disk.c").write_text(source)
            (root / "Makefile").write_text("obj-y += disk.o\n")
            (root / "config").write_text("")
            index = index_tree(root)
            build = import_build(root, root / "config", None, [], "fixture", capture_git=False)
            return Analyzer(index, build).run()

    def test_persistent_reservation_ops_follow_disk_registration(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "disk.c").write_text("""
struct pr_ops { int (*pr_register)(void); };
struct block_device_operations { const struct pr_ops *pr_ops; };
struct gendisk { const struct block_device_operations *fops; };
static int register_key(void) { return 0; }
static const struct pr_ops reservation_ops = { .pr_register = register_key };
static const struct block_device_operations disk_ops = { .pr_ops = &reservation_ops };
static struct gendisk disk = { .fops = &disk_ops };
static int setup(void) { return add_disk(&disk); }
module_init(setup);
""")
            (root / "Makefile").write_text("obj-y += disk.o\n")
            (root / "config").write_text("")
            index = index_tree(root)
            build = import_build(root, root / "config", None, [], "fixture", capture_git=False)
            result = Analyzer(index, build).run()
        item = next(i for i in result["interfaces"] if i["object"] == "reservation_ops"
                    and i["operation"] == "pr_register")
        self.assertEqual(item["handler"], "register_key")
        self.assertEqual(item["family"], "block")
        self.assertTrue(any(p["api"] == "add_disk" and p["root_resolved"]
                            for p in item["registration_paths"]))

    def test_factory_return_and_output_parameter_preserve_disk_fops(self):
        result = self.analyze_source("""
struct block_device_operations { int (*poll_bio)(void); };
struct gendisk { const struct block_device_operations *fops; };
struct mapped_device { struct gendisk *disk; struct gendisk *other; };
static int bio_poll(void) { return 0; }
static int wrong_poll(void) { return 0; }
static const struct block_device_operations bio_ops = { .poll_bio = bio_poll };
static const struct block_device_operations wrong_ops = { .poll_bio = wrong_poll };
static struct mapped_device *make(void) {
    struct mapped_device *md = allocate_md();
    md->disk->fops = &bio_ops;
    md->other->fops = &wrong_ops;
    return md;
}
static int create(struct mapped_device **result) {
    struct mapped_device *md = make();
    *result = md;
    return 0;
}
static int setup(struct mapped_device *md) { return add_disk(md->disk); }
static int init(void) {
    struct mapped_device *md;
    create(&md);
    setup(md);
    return 0;
}
module_init(init);
""")
        items = {item["object"]: item for item in result["interfaces"]}
        self.assertEqual(items["bio_ops"]["registration_state"], "CONDITIONAL")
        path = items["bio_ops"]["registration_paths"][0]
        self.assertTrue(path["root_resolved"])
        self.assertEqual([step["kind"] for step in path["origin_flow"]],
                         ["FOPS_ASSIGNMENT", "FUNCTION_RETURN", "OUTPUT_PARAMETER", "CALL_ARGUMENT"])
        self.assertIn("FOPS_VALUE_SURVIVES_TO_REGISTRATION", path["runtime_conditions"])
        self.assertEqual(items["wrong_ops"]["registration_state"], "UNKNOWN")
        self.assertFalse(items["wrong_ops"]["registration_paths"])

    def test_factory_assignment_requires_prior_matching_output_call(self):
        result = self.analyze_source("""
struct block_device_operations { int (*poll_bio)(void); };
struct gendisk { const struct block_device_operations *fops; };
struct mapped_device { struct gendisk *disk; };
static int bio_poll(void) { return 0; }
static const struct block_device_operations bio_ops = { .poll_bio = bio_poll };
static struct mapped_device *make(void) {
    struct mapped_device *md = allocate_md();
    md->disk->fops = &bio_ops;
    return md;
}
static int create(struct mapped_device **result) {
    struct mapped_device *md = make();
    *result = md;
    return 0;
}
static int setup(struct mapped_device *md) { return add_disk(md->disk); }
static int init(void) {
    struct mapped_device *md;
    setup(md);
    create(&md);
    return 0;
}
module_init(init);
""")
        item = next(item for item in result["interfaces"] if item["object"] == "bio_ops")
        self.assertEqual(item["registration_state"], "UNKNOWN")
        self.assertFalse(item["registration_paths"])

    def test_factory_from_unrelated_caller_does_not_prove_registration(self):
        result = self.analyze_source("""
struct block_device_operations { int (*poll_bio)(void); };
struct gendisk { const struct block_device_operations *fops; };
struct mapped_device { struct gendisk *disk; };
static int bio_poll(void) { return 0; }
static const struct block_device_operations bio_ops = { .poll_bio = bio_poll };
static struct mapped_device *make(void) {
    struct mapped_device *md = allocate_md();
    md->disk->fops = &bio_ops;
    return md;
}
static int create(struct mapped_device **result) {
    struct mapped_device *md = make();
    *result = md;
    return 0;
}
static int setup(struct mapped_device *md) { return add_disk(md->disk); }
static int unused_caller(void) {
    struct mapped_device *md;
    create(&md);
    return setup(md);
}
static int actual_init(void) {
    struct mapped_device *md;
    return setup(md);
}
module_init(actual_init);
""")
        item = next(item for item in result["interfaces"] if item["object"] == "bio_ops")
        self.assertEqual(item["registration_state"], "UNKNOWN")
        self.assertFalse(item["registration_paths"])

    def test_later_local_reassignment_shadows_factory_result(self):
        result = self.analyze_source("""
struct block_device_operations { int (*poll_bio)(void); };
struct gendisk { const struct block_device_operations *fops; };
struct mapped_device { struct gendisk *disk; };
static int bio_poll(void) { return 0; }
static const struct block_device_operations bio_ops = { .poll_bio = bio_poll };
static struct mapped_device *make(void) {
    struct mapped_device *md = allocate_md();
    md->disk->fops = &bio_ops;
    return md;
}
static int create(struct mapped_device **result) {
    struct mapped_device *md = make();
    *result = md;
    return 0;
}
static int setup(struct mapped_device *md) { return add_disk(md->disk); }
static int init(void) {
    struct mapped_device *md;
    create(&md);
    md = unrelated_md();
    return setup(md);
}
module_init(init);
""")
        item = next(item for item in result["interfaces"] if item["object"] == "bio_ops")
        self.assertEqual(item["registration_state"], "UNKNOWN")
        self.assertFalse(item["registration_paths"])

    def test_later_fops_assignment_shadows_factory_result(self):
        result = self.analyze_source("""
struct block_device_operations { int (*poll_bio)(void); };
struct gendisk { const struct block_device_operations *fops; };
struct mapped_device { struct gendisk *disk; };
static int old_poll(void) { return 0; }
static int new_poll(void) { return 0; }
static const struct block_device_operations old_ops = { .poll_bio = old_poll };
static const struct block_device_operations new_ops = { .poll_bio = new_poll };
static struct mapped_device *make(void) {
    struct mapped_device *md = allocate_md();
    md->disk->fops = &old_ops;
    md->disk->fops = &new_ops;
    return md;
}
static int create(struct mapped_device **result) {
    struct mapped_device *md = make();
    *result = md;
    return 0;
}
static int setup(struct mapped_device *md) { return add_disk(md->disk); }
static int init(void) {
    struct mapped_device *md;
    create(&md);
    return setup(md);
}
module_init(init);
""")
        items = {item["object"]: item for item in result["interfaces"]}
        self.assertEqual(items["old_ops"]["registration_state"], "UNKNOWN")
        self.assertFalse(items["old_ops"]["registration_paths"])
        self.assertEqual(items["new_ops"]["registration_state"], "CONDITIONAL")
        self.assertTrue(items["new_ops"]["registration_paths"])

    def test_registered_scsi_probe_reaches_block_disk(self):
        result = self.analyze_source("""
struct block_device_operations { int (*poll_bio)(void); };
struct gendisk { const struct block_device_operations *fops; };
struct device_driver { int (*probe)(void); };
struct scsi_driver { struct device_driver gendrv; };
static int bio_poll(void) { return 0; }
static const struct block_device_operations disk_ops = { .poll_bio = bio_poll };
static int disk_probe(void) {
    struct gendisk *disk = alloc_disk();
    disk->fops = &disk_ops;
    return device_add_disk(0, disk, 0);
}
static struct scsi_driver disk_driver = { .gendrv = { .probe = disk_probe } };
static int init(void) { return scsi_register_driver(&disk_driver.gendrv); }
module_init(init);
""")
        item = next(row for row in result["interfaces"] if row["object"] == "disk_ops")
        self.assertEqual(item["registration_state"], "CONDITIONAL")
        path = item["registration_paths"][0]
        self.assertEqual(len(item["registration_paths"]), 1)
        self.assertTrue(path["root_resolved"])
        self.assertEqual(path["api"], "device_add_disk")
        self.assertTrue(any(step["kind"] == "CALL" and step["function"] == "disk_probe"
                            for step in path["call_path"]))
        self.assertIn("DEVICE_MATCH", path["runtime_conditions"])

    def test_unregistered_scsi_probe_has_no_root(self):
        result = self.analyze_source("""
struct block_device_operations { int (*poll_bio)(void); };
struct gendisk { const struct block_device_operations *fops; };
struct device_driver { int (*probe)(void); };
struct scsi_driver { struct device_driver gendrv; };
static int bio_poll(void) { return 0; }
static const struct block_device_operations disk_ops = { .poll_bio = bio_poll };
static int disk_probe(void) {
    struct gendisk *disk = alloc_disk();
    disk->fops = &disk_ops;
    return device_add_disk(0, disk, 0);
}
static int empty_probe(void) { return 0; }
static struct scsi_driver disk_driver = { .gendrv = { .probe = disk_probe } };
static struct scsi_driver other_driver = { .gendrv = { .probe = empty_probe } };
static int init(void) { return scsi_register_driver(&other_driver.gendrv); }
module_init(init);
""")
        item = next(row for row in result["interfaces"] if row["object"] == "disk_ops")
        self.assertEqual(item["registration_state"], "UNKNOWN")
        self.assertFalse(any(path["root_resolved"] for path in item["registration_paths"]))

    def test_mmc_registration_reaches_only_registered_probe(self):
        result = self.analyze_source("""
struct block_device_operations { int (*poll_bio)(void); };
struct gendisk { const struct block_device_operations *fops; };
struct mmc_driver { int (*probe)(void); };
static int poll(void) { return 0; }
static const struct block_device_operations active_ops = { .poll_bio = poll };
static const struct block_device_operations inactive_ops = { .poll_bio = poll };
static int active_probe(void) {
    struct gendisk *disk = alloc_disk();
    disk->fops = &active_ops;
    return device_add_disk(0, disk, 0);
}
static int inactive_probe(void) {
    struct gendisk *disk = alloc_disk();
    disk->fops = &inactive_ops;
    return device_add_disk(0, disk, 0);
}
static struct mmc_driver active_driver = { .probe = active_probe };
static struct mmc_driver inactive_driver = { .probe = inactive_probe };
static int init(void) { return mmc_register_driver(&active_driver); }
module_init(init);
""")
        items = {row["object"]: row for row in result["interfaces"]}
        self.assertEqual(items["active_ops"]["registration_state"], "CONDITIONAL")
        self.assertEqual(len(items["active_ops"]["registration_paths"]), 1)
        self.assertEqual(items["active_ops"]["registration_paths"][0]["api"], "device_add_disk")
        self.assertTrue(items["active_ops"]["registration_paths"][0]["root_resolved"])
        self.assertEqual(items["inactive_ops"]["registration_state"], "UNKNOWN")
        self.assertFalse(any(path["root_resolved"] for path in items["inactive_ops"]["registration_paths"]))


if __name__ == "__main__":
    unittest.main()
