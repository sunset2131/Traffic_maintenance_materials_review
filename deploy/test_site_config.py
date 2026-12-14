import unittest
from pathlib import Path
import install

TEMPLATE = Path(__file__).with_name("site.ini.example").read_text(encoding="utf-8")
VALUES = dict(ENVIRONMENT_ID="lab1", PUBLIC_ORIGIN="https://portal.test:9443",
              NGINX_TRUSTED_CIDRS="172.30.249.1/32", DATABASE_URL="postgresql+psycopg://app:p%40s@db.test:5432/review",
              GOC_VERIFY_URL="https://goc.test/verify", AIOS_HOST="https://ai.test",
              AIOS_SDK_API_KEY="trial-$HOME#%\"'\\", AIOS_ASSISTANT_ID="a b", AIOS_EXTERNAL_USER_ID="service")


def sample(**overrides):
    text = TEMPLATE
    for key, value in {**VALUES, **overrides}.items():
        text = text.replace(key+" =\n", key+" = "+value+"\n")
    return text


class SiteConfigTests(unittest.TestCase):
    def test_exact(self):
        fields = install.parse(sample())
        for key, value in VALUES.items():
            self.assertEqual(fields[key], value)
        self.assertEqual(fields["AIOS_HANDOVER_ENABLED"], "false")
        self.assertEqual(fields["AIOS_MAX_CONCURRENCY"], "1")

    def test_required(self):
        with self.assertRaises(install.Stop) as ctx:
            install.parse(TEMPLATE)
        for key in VALUES:
            self.assertIn(key, str(ctx.exception))

    def test_strict(self):
        for text in (sample()+"\nKEY = private\n", sample()+"\n[site]\n", sample()+"  private\n",
                     sample()+"BACKUP_REFERENCE = private\n", sample(AIOS_HOST="http://fake.test"),
                     sample(DATABASE_URL="postgresql+psycopg://user:private@localhost/db"),
                     sample(GOC_VERIFY_URL="https://g.test/path?token=private"),
                     sample(AUTH_REVIEW_READ_CIDRS="10.0.0.0/8"), sample(NGINX_TRUSTED_CIDRS="0.0.0.0/0"),
                     sample(PUBLIC_ORIGIN="https://portal.test/path"), sample(ENVIRONMENT_ID="../bad")):
            with self.assertRaises(install.Stop) as caught:
                install.parse(text)
            self.assertNotIn("private", str(caught.exception))
