import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# Keyword typed after "@": letters and digits only (no space, no "_", which is a
# reserved character of the LinkedIn "little" text format)
LINKEDIN_MENTION_KEYWORD_RE = re.compile(r"[^\W_]+")
# Organization id pasted as a URN, a mention "@[Name](urn:li:organization:<ID>)" or the
# admin URL of the page
LINKEDIN_ORGANIZATION_ID_SOURCES_RE = re.compile(r"(?:urn:li:organization:|/company/)(\d+)")


class SocialLinkedinMention(models.Model):
    """A LinkedIn page that posts can mention by writing "@<keyword>".

    When a post is published on LinkedIn, "@<keyword>" becomes a mention of the
    page: `@[<name>](urn:li:organization:<id>)` in the "little" text format.
    """

    _name = "social.linkedin.mention"
    _description = "LinkedIn mention"
    _order = "keyword, id"
    _rec_name = "keyword"

    keyword = fields.Char(
        string="Keyword", required=True,
        help="Word to write after \"@\" in a post to mention this page, e.g. \"Odoo\" for \"@Odoo\". "
        "Letters and digits only, not case sensitive.")
    name = fields.Char(
        string="LinkedIn page name", required=True,
        help="Name of the page exactly as shown on LinkedIn, with the same upper and lower case. "
        "LinkedIn only links the mention when this name matches the full name of the page: "
        "otherwise the text is shown without a link.")
    linkedin_organization_id = fields.Char(
        string="LinkedIn organization ID", required=True,
        help="Number that identifies the page on LinkedIn. For a page you administer, it is in the URL "
        "of its admin view (linkedin.com/company/<ID>/admin). For another page, mention it once from "
        "LinkedIn in a post of your page: the Feed of Odoo then shows that post with "
        "\"@[Name](urn:li:organization:<ID>)\". The admin URL, the URN or that whole mention can be "
        "pasted as is: only the number is kept.")
    active = fields.Boolean(string="Active", default=True)

    _keyword_unique = models.UniqueIndex(
        "(lower(keyword)) WHERE active IS TRUE",
        "Another active LinkedIn mention already uses this keyword.",
    )

    @api.model
    def _linkedin_mention_normalize_values(self, values):
        """Remove a leading "@" from the keyword and keep only the number of a pasted URN or URL."""
        values = dict(values)
        if values.get("keyword"):
            values["keyword"] = values["keyword"].strip().lstrip("@").strip()
        if values.get("name"):
            values["name"] = values["name"].strip()
        if values.get("linkedin_organization_id"):
            organization_id = values["linkedin_organization_id"].strip()
            match = LINKEDIN_ORGANIZATION_ID_SOURCES_RE.search(organization_id)
            values["linkedin_organization_id"] = match.group(1) if match else organization_id
        return values

    @api.model_create_multi
    def create(self, vals_list):
        # A keyword archived earlier in the same transaction must be free for the
        # unique index (only active keywords)
        self.flush_model(["active", "keyword"])
        return super().create([self._linkedin_mention_normalize_values(values) for values in vals_list])

    def write(self, vals):
        return super().write(self._linkedin_mention_normalize_values(vals))

    @api.constrains("keyword")
    def _check_keyword(self):
        for mention in self:
            if not LINKEDIN_MENTION_KEYWORD_RE.fullmatch(mention.keyword or ""):
                raise ValidationError(_(
                    "The keyword \"%(keyword)s\" can only contain letters and digits, without spaces.",
                    keyword=mention.keyword))

    @api.constrains("linkedin_organization_id")
    def _check_linkedin_organization_id(self):
        for mention in self:
            if not (mention.linkedin_organization_id or "").isdigit():
                raise ValidationError(_(
                    "The LinkedIn organization ID must be a number (found \"%(value)s\").",
                    value=mention.linkedin_organization_id))

    @api.model
    def _linkedin_mention_lookup(self):
        """Active mentions and the regex that finds them in a text.

        "@<keyword>" only matches as a whole word: not inside an email address
        ("sales@odoo.com"), not followed by a letter, a digit or "_" ("@OdooX").
        The longest keyword wins when several share a prefix.

        :return: (compiled pattern or None, {lowercase keyword: mention})
        """
        mentions_by_keyword = {mention.keyword.lower(): mention for mention in self.search([])}
        if not mentions_by_keyword:
            return None, {}
        keywords = sorted(mentions_by_keyword, key=len, reverse=True)
        pattern = re.compile(
            r"(?<![\w@])@(%s)(?!\w)" % "|".join(re.escape(keyword) for keyword in keywords),
            re.IGNORECASE)
        return pattern, mentions_by_keyword
