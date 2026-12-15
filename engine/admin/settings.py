from django import forms
from django.contrib import admin
from django.shortcuts import render
from django.urls import path, reverse
from django.utils.decorators import method_decorator
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.views.decorators.debug import sensitive_post_parameters

from engine.markdown import dropcaps
from engine.models import SiteSettings

from .library_switch import allowed, switch_library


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
            if allowed(request.user) and obj:
                return [
                    (name, {**opts, "fields": (*opts["fields"], "switch_link")})
                    if name == "Zotero Integration"
                    else (name, opts)
                    for name, opts in self.fieldsets
                ]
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

    list_display = ("site_name", "site_url", "scheduling", "zotero_last_sync_at")

    @admin.display(description="Scheduled publishing")
    def scheduling(self, obj):
        return "Enabled" if obj.enable_scheduled_publishing else "Off"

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
                "description": "Get an API key at zotero.org/settings/keys. Use Review library switch to change an existing connection. This requires access to change both settings and sources. You can still rotate or remove the API key.",
            },
        ),
    )
    readonly_fields = (
        "switch_link",
        "key_status",
        "zotero_last_sync_version",
        "zotero_last_sync_at",
    )

    @admin.display(description="Change library")
    def switch_link(self, obj):
        return format_html(
            '<a href="{}">Review library switch</a>',
            reverse("admin:engine_switch_library"),
        )

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.zotero_library_id:
            return (*self.readonly_fields, "zotero_library_type", "zotero_library_id")
        return self.readonly_fields

    @method_decorator(sensitive_post_parameters("replacement_key"))
    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        return super().changeform_view(request, object_id, form_url, extra_context)

    def save_model(self, request, obj, form, change):
        # A settings form may have been open while an incremental job completed.
        if change:
            current = SiteSettings.objects.select_for_update().get(pk=obj.pk)
            obj.zotero_last_sync_version = current.zotero_last_sync_version
            obj.zotero_last_sync_at = current.zotero_last_sync_at
        super().save_model(request, obj, form, change)

    def get_urls(self):
        custom = [
            path(
                "switch-library/",
                self.admin_site.admin_view(switch_library),
                {"model_admin": self},
                name="engine_switch_library",
            ),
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
