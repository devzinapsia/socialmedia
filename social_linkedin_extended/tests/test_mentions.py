from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import SocialLinkedinExtendedCase


@tagged("post_install", "-at_install")
class TestMentions(SocialLinkedinExtendedCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Mention = cls.env["social.linkedin.mention"]
        cls.odoo = cls.Mention.create({
            "keyword": "Odoo", "name": "Odoo", "linkedin_organization_id": "1234567"})
        cls.zinapsia = cls.Mention.create({
            "keyword": "Zinapsia", "name": "Zinapsia SRL", "linkedin_organization_id": "7654321"})

    def _format(self, text):
        return self.env["social.live.post"]._format_to_linkedin_little_text(text)

    def _published_commentary(self, message, user=None):
        """Publish a post with this message on both LinkedIn accounts, return the commentaries sent."""
        post = self.env["social.post"].create({
            "message": message,
            "account_ids": [(6, 0, self.social_accounts.ids)],
        })
        if user:
            post = post.with_user(user)
        with self.mock_linkedin_api() as api:
            post._action_post()
        self.assertEqual(post.live_post_ids.mapped("state"), ["posted", "posted"])
        return [call["json"]["commentary"] for call in api.calls_to("/rest/posts", "POST")]

    # ------------------------------------------------------------------
    # Text conversion
    # ------------------------------------------------------------------

    def test_mention_replaced(self):
        self.assertEqual(
            self._format("Built with @Odoo by @Zinapsia"),
            "Built with @[Odoo](urn:li:organization:1234567) by @[Zinapsia SRL](urn:li:organization:7654321)")

    def test_keyword_not_case_sensitive(self):
        """The name of the page is always the one of the catalog, whatever the case written."""
        self.assertEqual(self._format("@odoo @ODOO"),
                         "@[Odoo](urn:li:organization:1234567) @[Odoo](urn:li:organization:1234567)")

    def test_rest_of_text_escaped_as_core(self):
        self.assertEqual(
            self._format("(new) @Odoo_app [beta] #odoo @Unknown"),
            "\\(new\\) \\@Odoo\\_app \\[beta\\] \\#odoo \\@Unknown")
        self.assertEqual(self._format("Hi @Odoo, see (this)."),
                         "Hi @[Odoo](urn:li:organization:1234567), see \\(this\\).")

    def test_whole_words_only(self):
        self.assertEqual(self._format("Write to sales@odoo.com"), "Write to sales\\@odoo.com")
        self.assertEqual(self._format("@OdooX and @Odoo2"), "\\@OdooX and \\@Odoo2")
        self.assertEqual(self._format("@@Odoo"), "\\@\\@Odoo")
        for text in ("@Odoo.", "@Odoo!", "@Odoo\n", "(@Odoo)", "@Odoo's"):
            self.assertIn("@[Odoo](urn:li:organization:1234567)", self._format(text), text)

    def test_longest_keyword_wins(self):
        self.Mention.create({
            "keyword": "OdooArgentina", "name": "Odoo Argentina", "linkedin_organization_id": "42"})
        self.assertEqual(self._format("@OdooArgentina @Odoo"),
                         "@[Odoo Argentina](urn:li:organization:42) @[Odoo](urn:li:organization:1234567)")

    def test_page_name_escaped(self):
        self.odoo.name = "Odoo (BE)"
        self.assertEqual(self._format("@Odoo"), "@[Odoo \\(BE\\)](urn:li:organization:1234567)")

    def test_archived_mention_ignored(self):
        self.odoo.action_archive()
        self.assertEqual(self._format("@Odoo"), "\\@Odoo")

    def test_empty_catalog_same_as_core(self):
        self.Mention.search([]).unlink()
        text = "Hi @Odoo (test) [x] _y_ #z"
        self.assertEqual(self._format(text), "Hi \\@Odoo \\(test\\) \\[x\\] \\_y\\_ \\#z")
        self.assertEqual(self._format(""), "")

    # ------------------------------------------------------------------
    # Catalog
    # ------------------------------------------------------------------

    def test_values_normalized(self):
        mention = self.Mention.create({
            "keyword": " @Acme ", "name": " Acme Corp ",
            "linkedin_organization_id": "urn:li:organization:555"})
        self.assertEqual((mention.keyword, mention.name, mention.linkedin_organization_id),
                         ("Acme", "Acme Corp", "555"))
        mention.linkedin_organization_id = "https://www.linkedin.com/company/777/admin/dashboard/"
        self.assertEqual(mention.linkedin_organization_id, "777")
        # Mention copied from the Feed of Odoo (post where LinkedIn itself added the mention)
        mention.linkedin_organization_id = "@[Acme Corp](urn:li:organization:888)"
        self.assertEqual(mention.linkedin_organization_id, "888")

    def test_invalid_values(self):
        with self.assertRaises(ValidationError):
            self.Mention.create({"keyword": "Two words", "name": "X", "linkedin_organization_id": "1"})
        with self.assertRaises(ValidationError):
            self.Mention.create({"keyword": "under_score", "name": "X", "linkedin_organization_id": "1"})
        with self.assertRaises(ValidationError):
            self.Mention.create({"keyword": "Acme", "name": "X", "linkedin_organization_id": "acme"})

    @mute_logger("odoo.sql_db")
    def test_keyword_unique_among_active(self):
        with self.assertRaises(Exception):
            self.Mention.create({"keyword": "ODOO", "name": "Other", "linkedin_organization_id": "1"})

    def test_keyword_reusable_once_archived(self):
        self.odoo.action_archive()
        new = self.Mention.create({"keyword": "Odoo", "name": "Odoo", "linkedin_organization_id": "99"})
        self.assertEqual(self._format("@Odoo"), "@[Odoo](urn:li:organization:99)")
        self.assertTrue(new.active)

    def test_access(self):
        self.assertEqual(self.Mention.with_user(self.social_user).search([]), self.odoo | self.zinapsia)
        with self.assertRaises(AccessError):
            self.Mention.with_user(self.social_user).create({
                "keyword": "Acme", "name": "Acme", "linkedin_organization_id": "1"})
        self.Mention.with_user(self.social_manager).create({
            "keyword": "Acme", "name": "Acme", "linkedin_organization_id": "1"})

    # ------------------------------------------------------------------
    # Publication
    # ------------------------------------------------------------------

    def test_post_published_with_mentions(self):
        commentaries = self._published_commentary("Built with @Odoo (v19) by @Zinapsia")
        self.assertEqual(commentaries, [
            "Built with @[Odoo](urn:li:organization:1234567) \\(v19\\) by "
            "@[Zinapsia SRL](urn:li:organization:7654321)"] * 2)

    def test_post_published_by_social_user(self):
        """A Social Marketing user can't edit the catalog but their posts get the mentions."""
        commentaries = self._published_commentary("Hi @Odoo", user=self.social_user)
        self.assertEqual(commentaries, ["Hi @[Odoo](urn:li:organization:1234567)"] * 2)

    def test_first_comment_not_converted(self):
        post = self.env["social.post"].create({
            "message": "Hi @Odoo",
            "account_ids": [(6, 0, self.account.ids)],
            "linkedin_first_comment": "Thanks @Odoo",
        })
        with self.mock_linkedin_api() as api:
            post._action_post()
        self.assertEqual(api.comment_posts[0]["json"]["message"]["text"], "Thanks @Odoo")
