from datetime import timedelta

from freezegun import freeze_time
from lxml import etree

from odoo import fields
from odoo.tests import Form, tagged

from odoo.addons.social.tests.tools import mock_void_external_calls

from .common import SocialLinkedinExtendedCase

COMMENT = "Read more"


@tagged("post_install", "-at_install")
class TestOdoo20(SocialLinkedinExtendedCase):
    """Odoo 20 has its own first comment, in the same field, and its own mentions."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.campaign = cls.env["utm.campaign"].create({
            "name": "Launch", "linkedin_first_comment_template": "Comment of the campaign"})
        other_media = cls.env["social.media"].create({"name": "Other", "media_type": False})
        with mock_void_external_calls():
            cls.other_account = cls.env["social.account"].create({
                "media_id": other_media.id, "name": "Other account"})

    def _new_post(self, **values):
        return self.env["social.post"].create({
            "message": "Hello", "account_ids": [(6, 0, self.social_accounts.ids)],
            "is_split_per_media": False, **values})

    def test_views_load(self):
        views = self.env["ir.ui.view"].browse(self.env["ir.model.data"].search([
            ("module", "=", "social_linkedin_extended"), ("model", "=", "ir.ui.view"),
        ]).mapped("res_id"))
        self.assertTrue(views)
        for view in views:
            root = view.inherit_id or view
            self.env[view.model].get_view(root.id, root.type)

    def test_diagnostics_button_in_a_visible_header(self):
        """The core hides the header of the accounts without livechat, like the LinkedIn ones."""
        view = self.env["social.account"].with_user(self.social_manager).get_view(
            self.env.ref("social.social_account_view_form").id, "form")
        header = etree.fromstring(view["arch"]).find(".//header")
        self.assertEqual(header.get("invisible"), "(not has_livechat) and (media_type != 'linkedin')")
        buttons = {button.get("name"): button.get("invisible") for button in header.findall("button")}
        self.assertEqual(buttons["action_register_webhook"], "not has_livechat")
        self.assertEqual(buttons["action_delete_webhook"], "not has_livechat")
        self.assertEqual(buttons["action_open_linkedin_comment_test"], "media_type != 'linkedin'")

    # ------------------------------------------------------------------
    # First comment
    # ------------------------------------------------------------------

    def test_common_first_comment_posted_once(self):
        post = self._new_post(first_comment=COMMENT)
        self.assertEqual(post.linkedin_first_comment, COMMENT)
        with self.mock_linkedin_api() as api:
            post._action_post()
        self.assertEqual(len(api.comment_posts), 2, "One comment per account, not two")
        self.assertEqual(post.live_post_ids.mapped("linkedin_comment_state"), ["posted", "posted"])

    def test_replies_from_the_feed_still_sent(self):
        with self.mock_linkedin_api() as api:
            self.env["social.stream.post"]._linkedin_comment_add(self.account, "urn:li:share:1", "Thanks")
        self.assertEqual(len(api.comment_posts), 1)

    def test_common_first_comment_wins_over_the_campaign(self):
        post = self._new_post(first_comment=COMMENT, utm_campaign_id=self.campaign.id)
        self.assertEqual(post.linkedin_first_comment, COMMENT)
        post.first_comment = "Changed"
        self.assertEqual(post.linkedin_first_comment, "Changed")
        post.first_comment = False
        self.assertEqual(post.linkedin_first_comment, "Comment of the campaign")

    def test_campaign_comment_only_for_linkedin(self):
        post = self._new_post(utm_campaign_id=self.campaign.id)
        self.assertEqual(post.linkedin_first_comment, "Comment of the campaign")
        self.assertFalse(post.first_comment)
        for name in set(post._first_comment_fields().values()) - {"linkedin_first_comment"}:
            self.assertFalse(post[name])

    def test_split_post_keeps_its_comment(self):
        post = self._new_post(first_comment=COMMENT, is_split_per_media=True, linkedin_first_comment="For LinkedIn")
        post.first_comment = "Changed"
        post.utm_campaign_id = self.campaign
        self.assertEqual(post.linkedin_first_comment, "For LinkedIn")

    def test_form_not_split(self):
        with Form(self.env["social.post"].with_user(self.social_user)) as form:
            form.account_ids.add(self.account)
            form.is_split_per_media = False
            form.message = "Hello"
            form.linkedin_first_comment = "Written for LinkedIn"
            form.utm_campaign_id = self.campaign
        self.assertEqual(form.record.linkedin_first_comment, "Written for LinkedIn")
        self.assertFalse(form.record.first_comment)

    def test_long_common_comment_without_linkedin(self):
        """The limit of LinkedIn must not block a post for other media."""
        post = self._new_post(account_ids=[(6, 0, self.other_account.ids)], first_comment="x" * 1500)
        self.assertEqual(len(post.first_comment), 1500)

    def test_comment_waits_for_the_date_of_linkedin(self):
        """One media is published now, LinkedIn later: its comment goes with it."""
        date = fields.Datetime.now() + timedelta(hours=2)
        post = self._new_post(
            account_ids=[(6, 0, (self.account | self.other_account).ids)], is_split_per_media=True,
            linkedin_message="Hello", linkedin_first_comment=COMMENT, linkedin_scheduled_date=date)
        with self.mock_linkedin_api() as api:
            post.action_add_to_queue()
        live_post = post.live_post_ids.filtered(lambda live_post: live_post.account_id == self.account)
        self.assertEqual((live_post.state, live_post.linkedin_comment_state), ("posting", "pending"))
        self.assertFalse(api.calls)
        with freeze_time(date + timedelta(minutes=1)), self.mock_linkedin_api() as api:
            self.env["social.live.post"]._cron_retry_linkedin_first_comments()
            self.assertFalse(api.calls, "No comment before the post")
            self.env["social.post"]._cron_publish_scheduled()
        self.assertEqual((live_post.state, live_post.linkedin_comment_state), ("posted", "posted"))
        self.assertEqual(len(api.comment_posts), 1)

    def test_cancelled_post_has_no_pending_comment(self):
        date = fields.Datetime.now() + timedelta(hours=2)
        post = self._new_post(
            account_ids=[(6, 0, (self.account | self.other_account).ids)], is_split_per_media=True,
            linkedin_message="Hello", linkedin_first_comment=COMMENT, linkedin_scheduled_date=date)
        post.action_add_to_queue()
        live_post = post.live_post_ids.filtered(lambda live_post: live_post.account_id == self.account)
        live_post.with_user(self.social_user).action_cancel()
        self.assertEqual((live_post.state, live_post.linkedin_comment_state), ("cancel", "none"))

    # ------------------------------------------------------------------
    # Mentions
    # ------------------------------------------------------------------

    def test_mention_of_the_core_wins_over_the_catalog(self):
        self.env["social.linkedin.mention"].create({
            "keyword": "odoo", "name": "Odoo", "linkedin_organization_id": "1234567"})
        post = self._new_post(
            message="@odoo-argentina and @Odoo", account_ids=[(6, 0, self.account.ids)],
            social_post_mentions='{"linkedin": {"odoo-argentina": '
                                 '{"member": "urn:li:organization:42", "full_name": "Odoo Argentina"}}}')
        with self.mock_linkedin_api() as api:
            post._action_post()
        self.assertEqual(api.calls_to("/rest/posts", "POST")[0]["json"]["commentary"],
                         "@[Odoo Argentina](urn:li:organization:42) and @[Odoo](urn:li:organization:1234567)")
