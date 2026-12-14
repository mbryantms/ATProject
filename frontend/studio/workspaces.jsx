import { Field, Inline, Section, Native, Versions, Attachments } from './controls';
import { Button } from './ui/button';
import {
  Images,
  Quote,
  ChevronRight,
  CalendarDays,
  Check,
  BookMarked,
} from 'lucide-react';

const article = (name) => document.getElementById('id_' + name);
const markdownHelp = document.querySelector('#studio-widgets [data-md-helper-open]');
const note = document.querySelector('.desk-revision-note');
const copy = document.querySelector('.desk-copy');

export function Details() {
  return (
    <>
      <Section
        title="Summary"
        wide
      >
        <Field
          name="description"
          label="Short description"
          hint="Used in listings and as the default search summary."
        />
        <Field
          name="abstract"
          hint="Introduce the article above its opening paragraph. Markdown is supported."
        />
      </Section>
      <Section title="Byline and address">
        <Field name="author" />
        <Field
          name="co_authors"
          label="Co-authors"
        />
        <Field
          name="slug"
          label="Article URL"
          hint="Leave blank on a new post to generate it from the title. Changing an existing address creates a redirect."
        />
        <Field name="language" />
      </Section>
      <Section title="Classification">
        <Field name="categories" />
        <Field name="tags" />
        <Field name="series" />
        <Field name="series_order" />
      </Section>
      <Section
        title="Search and sharing"
        wide
      >
        <Field name="meta_description" />
        <Field name="canonical_url" />
        <Field
          name="og_image_url"
          label="Social preview image URL"
        />
        <Field
          name="noindex"
          label="Exclude from search engines"
        />
      </Section>
    </>
  );
}
export function Research({ write }) {
  return (
    <>
      <Section
        title="Evidence and limitations"
        wide
      >
        <Field
          name="research_review"
          label="Require research review"
          hint="Check citations, media, alt text and the evidence note before publication."
        />
        <Field
          name="evidence_note"
          label="Public evidence note"
          hint="What do the sources establish? Explain uncertainties or gaps in the evidence."
        />
      </Section>
      <Inline
        name="citations"
        title="Cited sources"
        hint="After saving and indexing the article, add reference annotations here. Keep page numbers in the inline citation and recommendations in Further reading."
      />
      <Button
        variant="outline"
        type="button"
        onClick={() => write('.mk-cite-picker-btn')}
      >
        <Quote />
        Cite a source in the article
      </Button>
      <Inline
        name="further_reading"
        title="Further reading"
        hint="Recommend additional works in the order readers should see them."
      />
      <Inline
        name="incoming_links"
        title="Links to this article"
      />
      <Inline
        name="similar_outgoing"
        title="Related reading"
      />
    </>
  );
}
export function Presentation({ write }) {
  return (
    <>
      <Section title="Reading experience">
        <Field
          name="show_toc"
          label="Table of contents"
          compact
        />
        <Field
          name="first_line_caps"
          label="Opening small caps"
          compact
        />
        <Field
          name="dropcap_style"
          label="Drop cap"
        />
        <Field
          name="citation_style"
          label="Citation format"
        />
      </Section>
      <Section
        title="Cover and placement"
        wide
      >
        <Field
          name="hero_image_url"
          label="Cover image URL"
        />
        <div className="st-grid">
          <Field
            name="is_featured"
            label="Feature article"
          />
          <Field
            name="is_pinned"
            label="Pin article"
          />
          <Field name="pin_order" />
        </div>
      </Section>
      <Button
        variant="outline"
        type="button"
        onClick={() => write('[data-studio-media]')}
      >
        <Images />
        Browse or upload media
      </Button>
      <Attachments />
      <Section title="Reader interaction">
        <Field name="allow_comments" />
        <Field name="rating" />
      </Section>
    </>
  );
}
export function History() {
  return (
    <>
      <Section
        title="Revision record"
        wide
      >
        <Native node={note} />
        <Native node={copy} />
        <Field
          name="correction"
          label="Public correction"
          hint="Describe the change and how it affects the article’s conclusions."
        />
      </Section>
      <Versions />
      <Section title="Publication record">
        {['version', 'published_by', 'last_edited_by', 'created_at', 'updated_at'].map(
          (name) => (
            <Field
              name={name}
              key={name}
            />
          ),
        )}
      </Section>
      <Section title="Article statistics">
        {[
          'word_count',
          'reading_time_minutes',
          'view_count',
          'comment_count',
          'like_count',
        ].map((name) => (
          <Field
            name={name}
            key={name}
          />
        ))}
      </Section>
      <Section title="Trash">
        <Field
          name="is_deleted"
          label="Move to trash"
        />
        <Field name="deleted_at" />
      </Section>
    </>
  );
}
export function Write({ go, words, page }) {
  const body = page ? 'content' : 'content_markdown';
  const author = page
    ? article('slug').value || 'Set page URL'
    : [...article('author').selectedOptions, ...article('co_authors').selectedOptions]
        .map((o) => o.text)
        .join(', ') || 'Choose author';
  const language = page ? 'Page address' : article('language').value;
  return (
    <div className="st-writing">
      <Field
        name="title"
        compact
      />
      <Field
        name="subtitle"
        compact
      />
      <button
        className="st-byline"
        type="button"
        onClick={() => go('details', page ? 'slug' : 'author')}
      >
        {author}
        <span>·</span>
        {language || 'Language'}
        <ChevronRight size={13} />
      </button>
      <div className="st-manuscript">
        <div className="st-tools">
          <Button
            type="button"
            size="sm"
            variant="ghost"
            onClick={() => document.querySelector('.mk-cite-picker-btn').click()}
          >
            <Quote />
            Cite<span> a source</span>
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            data-studio-media=""
          >
            <Images />
            Media
          </Button>
          <Native
            node={markdownHelp}
            className="st-markdown-help"
          />
        </div>
        <Field
          name={body}
          compact
        />
        <div className="st-stats">
          <span>
            {words.toLocaleString()} {words === 1 ? 'word' : 'words'} ·{' '}
            {Math.max(1, Math.round(words / 225))} min read
          </span>
          <span data-recovery="" />
        </div>
      </div>
      <p className="st-help st-upload">
        {article(body).dataset.cmUploadUrl
          ? 'Pasted and dropped files go to public media. Store private evidence under Sources.'
          : 'Direct uploads are unavailable for this record.'}
      </p>
    </div>
  );
}

export function Inspector({ outcome, go }) {
  return (
    <aside
      aria-label="Editorial review"
      id="studio-review"
      tabIndex={-1}
    >
      <Section title="Publication">
        <Field
          name="status"
          compact
        />
        <Field
          name="visibility"
          label="Audience"
          compact
        />
        <div className="st-full">
          <p className="st-help">{outcome}</p>
          <details
            className="st-schedule"
            open={article('status').value === 'scheduled' || undefined}
          >
            <summary>
              <CalendarDays size={15} />
              Schedule and expiration
              <ChevronRight size={14} />
            </summary>
            <p className="st-help">All times use New York time.</p>
            <Field
              name="published_at"
              label="Publication"
              compact
            />
            <Field
              name="expire_at"
              label="Expiration"
              compact
            />
          </details>
        </div>
      </Section>
      <div data-checks="" />
      <Section title="Editorial assessment">
        <Field
          name="certainty"
          compact
        />
        <Field
          name="importance"
          compact
        />
        <div className="st-full">
          <p className="st-help">
            Rate your confidence in the article’s accuracy and its impact on a wider
            audience from 1 to 10.
          </p>
        </div>
        <div className="st-full">
          <Field
            name="completion_status"
            label="Writing progress"
            hint="A label for readers. Publication is controlled by status."
          />
        </div>
      </Section>
      <button
        type="button"
        className="st-inspector-link"
        onClick={() => go('research', 'evidence_note')}
      >
        <BookMarked size={15} /> Evidence and sources{' '}
        {article('evidence_note')?.value && <Check size={14} />}
        <ChevronRight size={14} />
      </button>
    </aside>
  );
}
