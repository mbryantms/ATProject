from django import forms
from django.contrib import admin
from django.shortcuts import render
from django.urls import path, reverse
from django.utils.safestring import mark_safe

from engine.markdown import dropcaps
from engine.models import SiteSettings


class SettingsForm(forms.ModelForm):
    # Keep the persisted key out of both editable and read-only form fields.
    replacement_key = forms.CharField(
        required=False,
        max_length=100,
        label="New Zotero API key",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="Leave blank to keep the current key. Enter a new one to replace it.",
    )
    remove_key = forms.BooleanField(
        required=False, label="Remove the saved key and disconnect Zotero"
    )

    class Meta:
        model = SiteSettings
        exclude = ("zotero_api_key",)

    def clean(self):
        data = super().clean()
        if data.get("replacement_key") and data.get("remove_key"):
            self.add_error("replacement_key", "Either replace the key or remove it.")
        return data

    def save(self, commit=True):
        obj = super().save(commit=False)
        if self.cleaned_data.get("remove_key"):
            obj.zotero_api_key = ""
        elif self.cleaned_data.get("replacement_key"):
            obj.zotero_api_key = self.cleaned_data["replacement_key"]
        if commit:
            obj.save()
            self.save_m2m()
        return obj


@admin.register(SiteSettings)
class SiteSettingsAdmin(admin.ModelAdmin):
    form = SettingsForm

    @admin.display(description="Zotero credentials")
    def key_status(self, obj):
        return "Key configured" if obj and obj.zotero_api_key else "No key saved"

    def get_fieldsets(self, request, obj=None):
        if self.has_change_permission(request, obj) or (
            obj is None and self.has_add_permission(request)
        ):
            return self.fieldsets
        return [
            (
                name,
                {
                    **opts,
                    "fields": tuple(
                        f
                        for f in opts["fields"]
                        if f not in ("replacement_key", "remove_key")
                    ),
                },
            )
            for name, opts in self.fieldsets
        ]

    class Media:
        # admin-post-aux.js + admin-post.css power the citation-style "?"
        # sample panel reused on this page.
        js = ("js/admin-post-aux.js",)
        css = {"all": ("css/admin-common.css", "css/admin-post.css")}

    list_display = ("__str__", "show_edit_buttons", "enable_scheduled_publishing")
    fieldsets = (
        (
            "Behavior",
            {
                "fields": ("show_edit_buttons", "enable_scheduled_publishing"),
            },
        ),
        (
            "SEO & Social",
            {
                "fields": (
                    "site_name",
                    "site_description",
                    "site_url",
                    "default_og_image_url",
                    "twitter_handle",
                ),
                "description": "Site-wide defaults for search engines and social sharing.",
            },
        ),
        (
            "Bibliography",
            {
                "fields": ("default_citation_style",),
                "description": "Default citation formatting style for all posts.",
            },
        ),
        (
            "Typography",
            {
                "fields": ("default_dropcap_style",),
                "description": (
                    "Dropcap on the opening paragraph of every post and page. "
                    "Off unless set here; each post or page can pick its own "
                    "style or switch it off. Authors can also mark any "
                    "paragraph with <code>::: {.dropcap-STYLE}</code>."
                ),
            },
        ),
        (
            "Zotero Integration",
            {
                "fields": (
                    "zotero_library_id",
                    "zotero_library_type",
                    "key_status",
                    "replacement_key",
                    "remove_key",
                    "zotero_last_sync_version",
                    "zotero_last_sync_at",
                ),
                "classes": ("collapse",),
                "description": "Configure Zotero sync. Get an API key at zotero.org/settings/keys.",
            },
        ),
    )
    readonly_fields = ("key_status", "zotero_last_sync_version", "zotero_last_sync_at")

    def get_urls(self):
        custom = [
            path(
                "dropcap-gallery/",
                self.admin_site.admin_view(self.dropcap_gallery_view),
                name="engine_sitesettings_dropcap_gallery",
            ),
        ]
        return custom + super().get_urls()

    def dropcap_gallery_view(self, request):
        """Every dropcap style rendered in real body text, on the site's own
        stylesheets, so what the picker's tile hints at can be judged in
        context. Standalone document (site CSS restyles the page root, so it
        cannot sit inside the admin chrome)."""
        sample = (
            "wandered lonely as a cloud that floats on high o'er vales and "
            "hills, when all at once I saw a crowd, a host, of golden "
            "daffodils; beside the lake, beneath the trees, fluttering and "
            "dancing in the breeze. Continuous as the stars that shine and "
            "twinkle on the milky way, they stretched in never-ending line "
            "along the margin of a bay."
        )
        quote = (
            "e look before and after, and pine for what is not: our "
            "sincerest laughter with some pain is fraught; our sweetest songs "
            "are those that tell of saddest thought.\u201d"
        )
        context = {
            "site_title": self.admin_site.site_title,
            "back_url": reverse("admin:engine_sitesettings_changelist"),
            "groups": dropcaps.grouped_styles(),
            "style_count": len(dropcaps.STYLES),
            "sample_letter": "I",
            "sample_rest": " " + sample,
            "quote_letter": "W",
            "quote_rest": quote,
        }
        return render(request, "admin/engine/dropcap_gallery.html", context)

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.name == "default_dropcap_style":
            from .widgets import DropcapPickerSelect

            kwargs["widget"] = DropcapPickerSelect(
                gallery_url=reverse("admin:engine_sitesettings_dropcap_gallery")
            )
            return super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == "default_citation_style":
            # Same curated dropdown the post admin uses, so the site-wide
            # default can't be a typo'd style name that silently falls back
            # to APA. The empty choice IS that fallback, labeled honestly.
            from .post import CITATION_STYLE_CHOICES, CITATION_STYLE_HELP_HTML

            choices = [("", "— apa (built-in fallback) —")] + [
                c for c in CITATION_STYLE_CHOICES if c[0]
            ]
            return forms.ChoiceField(
                choices=choices,
                required=False,
                initial=db_field.default,
                label=db_field.verbose_name.title(),
                help_text=mark_safe(
                    "Default CSL style for every post without an override."
                    + CITATION_STYLE_HELP_HTML
                ),
            )
        return super().formfield_for_dbfield(db_field, request, **kwargs)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
