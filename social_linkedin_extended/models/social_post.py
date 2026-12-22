from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# Maximum length of a LinkedIn comment. Not stated by the LinkedIn API
# documentation (LinkedIn help pages give 1000 or 1250 characters): the lowest
# figure is used, as agreed with the business
LINKEDIN_FIRST_COMMENT_MAX_LENGTH = 1000


class SocialPost(models.Model):
    _inherit = "social.post"

    linkedin_comment_live_post_ids = fields.One2many(
        "social.live.post", string="LinkedIn first comments",
        compute="_compute_linkedin_comment_live_post_ids",
        help="Posts by LinkedIn account with the status of their first comment.",
    )

    def _compute_first_comment_by_media(self):
        """The first comment common to every media wins, then the one written for LinkedIn, then the campaign."""
        super()._compute_first_comment_by_media()
        self._prefill_linkedin_first_comment()

    @api.onchange("utm_campaign_id", "account_ids")
    def _onchange_prefill_linkedin_first_comment(self):
        self._prefill_linkedin_first_comment()

    def write(self, vals):
        result = super().write(vals)
        if {"utm_campaign_id", "account_ids"} & set(vals) and "linkedin_first_comment" not in vals:
            self._prefill_linkedin_first_comment()
        return result

    def _prefill_linkedin_first_comment(self):
        """Pre-fill an empty LinkedIn first comment with the default comment of the campaign.

        A first comment already written (or edited) is never replaced. The campaign
        and the accounts are not dependencies of the compute of the core: it also
        fills the first comment of the other media, which must not change with them.
        """
        for post in self:
            template = post.utm_campaign_id.sudo().linkedin_first_comment_template
            if template and post.has_linkedin_account and not post.linkedin_first_comment:
                post.linkedin_first_comment = template

    @api.depends("live_post_ids.linkedin_comment_state")
    def _compute_linkedin_comment_live_post_ids(self):
        for post in self:
            post.linkedin_comment_live_post_ids = post.live_post_ids.filtered(
                lambda live_post: live_post.media_type == "linkedin"
                and live_post.linkedin_comment_state not in (False, "none"))

    @api.constrains("linkedin_first_comment", "first_comment", "account_ids")
    def _check_linkedin_first_comment(self):
        # The core copies the comment common to every media, even without a LinkedIn account
        for post in self.filtered(lambda post: post.has_linkedin_account and post.linkedin_first_comment):
            if not post.linkedin_first_comment.strip():
                raise ValidationError(_("The LinkedIn first comment cannot be empty or contain only spaces."))
            if len(post.linkedin_first_comment) > LINKEDIN_FIRST_COMMENT_MAX_LENGTH:
                raise ValidationError(_(
                    "The LinkedIn first comment is too long: %(length)s characters (max %(max)s).",
                    length=len(post.linkedin_first_comment), max=LINKEDIN_FIRST_COMMENT_MAX_LENGTH))
