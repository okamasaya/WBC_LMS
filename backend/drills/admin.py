from django.contrib import admin

from .models import Exam, Exercise, ExerciseItem, Option, Question


class OptionInline(admin.TabularInline):
    model = Option
    extra = 0


@admin.register(Exam)
class ExamAdmin(admin.ModelAdmin):
    list_display = ["title", "exam_id"]
    # Settings come from the configuration JSON, which checks them on import.
    readonly_fields = ["exam_id", "drill", "actual", "source_files"]


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ["question_id", "topic", "exam", "chapter", "question_type", "active"]
    list_filter = ["exam", "question_type", "chapter", "active"]
    search_fields = ["question_id", "topic", "question"]
    inlines = [OptionInline]


class ReadOnly:
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class ItemInline(ReadOnly, admin.TabularInline):
    model = ExerciseItem
    extra = 0
    fields = ["position", "question", "question_mode", "choice", "is_correct", "understanding", "answered_at"]


@admin.register(Exercise)
class ExerciseAdmin(ReadOnly, admin.ModelAdmin):
    list_display = ["created_at", "user", "exam", "kind", "finished_at"]
    list_filter = ["exam", "kind"]
    inlines = [ItemInline]
