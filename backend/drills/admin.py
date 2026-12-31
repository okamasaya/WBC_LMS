from django.contrib import admin

from .models import Exercise, ExerciseItem, Option, Question


class OptionInline(admin.TabularInline):
    model = Option
    extra = 0


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ["question_id", "topic", "exam_id", "chapter", "question_type", "active"]
    list_filter = ["exam_id", "question_type", "chapter", "active"]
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
    fields = ["position", "question", "question_mode", "choice", "is_correct", "answered_at"]


@admin.register(Exercise)
class ExerciseAdmin(ReadOnly, admin.ModelAdmin):
    list_display = ["created_at", "user", "exam_id", "mode", "finished_at"]
    list_filter = ["exam_id"]
    inlines = [ItemInline]
