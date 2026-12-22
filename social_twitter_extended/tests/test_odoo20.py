from odoo.tests import tagged

from .common import SocialTwitterExtendedCase


@tagged("post_install", "-at_install")
class TestOdoo20(SocialTwitterExtendedCase):

    def test_views_load(self):
        views = self.env["ir.ui.view"].browse(self.env["ir.model.data"].search([
            ("module", "=", "social_twitter_extended"), ("model", "=", "ir.ui.view"),
        ]).mapped("res_id"))
        self.assertTrue(views)
        for view in views.filtered("model"):
            root = view.inherit_id or view
            self.env[view.model].get_view(root.id, root.type)

    def test_articles_restricted_by_company(self):
        company = self.env["res.company"].create({"name": "Other company"})
        self.social_accounts.write({"is_pro_account": True})
        self.social_accounts[1].company_id = company
        articles = self.env["social.x.article"].create([
            {"title": account.name, "body": "<p>Text</p>", "account_id": account.id}
            for account in self.social_accounts])
        self.assertEqual(self.env["social.x.article"].with_user(self.social_user).search([
            ("id", "in", articles.ids)]), articles[0])

    def test_access_rights(self):
        for name in ("social.x.article", "social.post.thread.line", "social.live.post.follow.up"):
            for operation in ("read", "write", "create", "unlink"):
                self.assertTrue(self.env[name].with_user(self.social_user).has_access(operation))
                self.assertFalse(self.env[name].with_user(self.user_emp).has_access(operation))

    def _thread_with_core_comment(self):
        self.social_account.social_account_handle = "zinapsia"
        return self.env["social.post"].create({
            "message": "Main post", "account_ids": [(6, 0, self.social_account.ids)],
            "is_split_per_media": False, "first_comment": "Comment",
            "is_thread": True, "thread_line_ids": [(0, 0, {"body": "Second"}), (0, 0, {"body": "Third"})],
        })

    @staticmethod
    def _chain(api):
        return [(call["json"]["text"], (call["json"].get("reply") or {}).get("in_reply_to_tweet_id"))
                for call in api.tweet_calls]

    def test_first_comment_of_the_core_with_a_thread(self):
        """Odoo 20 posts its own first comment under the main post; the thread keeps its chain."""
        post = self._thread_with_core_comment()
        with self.mock_x_api() as api:
            post.action_post_now()
        self.assertEqual(
            self._chain(api),
            [("Main post", None), ("Comment", "1001"), ("Second", "1001"), ("Third", "1003")])
        self.assertEqual(post.live_post_ids.state, "posted")

    def test_retry_when_the_comment_of_the_core_breaks(self):
        """An unexpected answer to the comment of the core fails the post: Retry must not publish it again."""
        post = self._thread_with_core_comment()
        with self.mock_x_api(json_on={2: "<html>Bad gateway</html>"}):
            post.action_post_now()
        live_post = post.live_post_ids
        self.assertEqual((live_post.state, live_post.twitter_tweet_id), ("failed", "1001"))
        with self.mock_x_api() as api:
            live_post.action_retry_post()
        self.assertEqual(self._chain(api), [("Second", "1001"), ("Third", "1001")])
        self.assertEqual(live_post.state, "posted")
