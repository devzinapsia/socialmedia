from odoo import models

# Context key set while the core publishes a post on LinkedIn: this module posts
# the first comment itself, once, with its status, its errors and its retries
SKIP_CORE_FIRST_COMMENT = "social_linkedin_extended_skip_core_first_comment"


class SocialStreamPost(models.Model):
    _inherit = "social.stream.post"

    def _linkedin_comment_add(self, account_id, post_urn, message, comment_urn=None, attachment=None):
        if self.env.context.get(SKIP_CORE_FIRST_COMMENT):
            return {}
        return super()._linkedin_comment_add(
            account_id, post_urn, message, comment_urn=comment_urn, attachment=attachment)
